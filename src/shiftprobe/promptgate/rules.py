"""Ordered, local message transformations adapted from PromptGate v2.5 gateway/rules.py.

As in PromptGate, pattern and replacement use Python's re syntax. Only load
trusted rule sets. A rule is reported in the trace if it changes the messages
or if its regular expression fails to compile or expand.
"""

import re
from collections.abc import Iterable, Mapping
from copy import deepcopy
from typing import Any

ACTION_LABELS = {
    "insert_start": "开头插入消息",
    "insert_end": "末尾插入消息",
    "replace": "正则替换消息文本",
    "delete": "删除匹配的消息",
}

Record = dict[str, Any]


def _text_parts(content: list[Any]) -> Iterable[Record]:
    for part in content:
        if (
            isinstance(part, dict)
            and part.get("type") in ("text", "input_text", None)
            and isinstance(part.get("text"), str)
        ):
            yield part


def message_text(m: Mapping[str, Any]) -> str:
    """Return text content, skipping unrelated fields such as images and tool metadata."""
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(part["text"] for part in _text_parts(c))
    return "" if c is None else str(c)


def _replace_in_message(m: Record, pattern: re.Pattern[str], repl: str) -> bool:
    c = m.get("content")
    if isinstance(c, str):
        m["content"] = pattern.sub(repl, c)
        return bool(m["content"] != c)
    changed = False
    if isinstance(c, list):
        for part in _text_parts(c):
            old = part["text"]
            part["text"] = pattern.sub(repl, old)
            if part["text"] != old:
                changed = True
    return changed


def apply_rules(
    messages: Iterable[Mapping[str, Any]] | None,
    model: str | None,
    rules: Iterable[Mapping[str, Any]],
) -> tuple[list[Record], list[Record]]:
    """Apply rules to an isolated copy, returning new messages and an ordered trace.

    Each message is copied independently, including nested content arrays and
    tool calls. Modifying one experimental branch cannot contaminate its controls.
    """
    msgs = [deepcopy(dict(m)) for m in (messages or [])]
    applied: list[Record] = []
    for r in rules:
        if not r.get("enabled", 1):
            continue
        mm = (r.get("match_model") or "").strip()
        if mm and mm not in (model or ""):
            continue
        mc = (r.get("match_contains") or "").strip()
        if mc and not any(mc in message_text(m) for m in msgs):
            continue
        act = r.get("action")
        name = r.get("name") or f"规则#{r.get('id', '')}"
        trace: Record = {"id": r.get("id"), "name": name, "action": act}
        content = r.get("content") or ""
        try:
            if act in ("insert_start", "insert_end"):
                at_start = act == "insert_start"
                role = r.get("role") or ("system" if at_start else "user")
                msgs.insert(
                    0 if at_start else len(msgs), {"role": role, "content": deepcopy(content)}
                )
            elif act in ("replace", "delete") and r.get("pattern"):
                pat = re.compile(r["pattern"])
                if act == "replace":
                    changed = False
                    for m in msgs:
                        if _replace_in_message(m, pat, content):
                            changed = True
                    if not changed:
                        continue
                else:
                    keep = [m for m in msgs if not pat.search(message_text(m))]
                    if len(keep) == len(msgs):
                        continue
                    msgs = keep
            else:
                continue
        except (re.error, IndexError, OverflowError, RecursionError) as exc:
            trace["error"] = f"正则错误: {exc}"
        applied.append(trace)
    return msgs, applied
