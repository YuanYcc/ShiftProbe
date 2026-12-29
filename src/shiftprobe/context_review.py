"""Review one user-selected, sanitized request export offline. No database or gateway."""

import json
import re
from difflib import SequenceMatcher
from itertools import zip_longest
from pathlib import Path
from typing import Any

from .evaluation import unique_keys
from .privacy import Redactor
from .promptgate.ctxfmt import classify_messages
from .promptgate.translate import TARGETS, translate_text

Record = dict[str, Any]

# Supplement Redactor for token fields sometimes included in tool arguments.
_SECRET = re.compile(
    r"""(?i)\b(?:token|refresh[_-]?token|(?:client[_-]?)?secret|passwd|密码)["']?\s*[:=：]"""
)


def _decode(text: str) -> Record:
    try:
        value = json.loads(text, object_pairs_hook=unique_keys)
    except (ValueError, RecursionError):
        raise ValueError("invalid or ambiguous context JSON") from None
    if not isinstance(value, dict):
        raise ValueError("expected a request object")  # noqa: TRY004 - invalid JSON shape
    return value


def _messages(request: object, guard: Redactor) -> list[Record]:
    if isinstance(request, str):
        request = _decode(request)
    messages = request.get("messages") if isinstance(request, dict) else None
    if not isinstance(messages, list) or not messages:
        raise ValueError("expected a non-empty messages array")
    for message in messages:
        if not isinstance(message, dict):
            raise ValueError("expected a message object")  # noqa: TRY004 - invalid JSON shape
        role, body, calls = message.get("role"), message.get("content"), message.get("tool_calls")
        if not isinstance(role, str) or not role.strip():
            raise ValueError("missing message role")
        if calls is not None and (
            not isinstance(calls, list)
            or role != "assistant"
            or any(
                not isinstance(c, dict) or not isinstance(c.get("function"), dict) for c in calls
            )
        ):
            raise ValueError("invalid tool_calls")
        if isinstance(body, list):
            if not body or any(
                not isinstance(part, dict)
                or (
                    part.get("type") in (None, "text", "input_text")
                    and not isinstance(part.get("text"), str)
                )
                for part in body
            ):
                raise ValueError("invalid content parts")
        elif not isinstance(body, str) and not (body is None and calls):
            raise ValueError("missing or invalid content")

        # Check both JSON keys and decoded strings, including JSON-in-string arguments.
        encoded = json.dumps(message, ensure_ascii=False, allow_nan=False)
        encoded.encode("utf-8")  # Reject unpaired surrogates before any output.
        if (
            guard.clean(encoded) != encoded
            or guard.tree(message) != message
            or _SECRET.search(encoded.replace('\\"', '"'))
        ):
            raise ValueError("sensitive message blocked, remove credentials before review")
    return messages


def _describe(messages: list[Record], target: str | None) -> list[Record]:
    entries = []
    for index, row in enumerate(classify_messages(messages), start=1):
        entry = {key: row[key] for key in ("role", "kind", "label")}
        entry.update(index=index, text=row["detail"])
        if target is not None:
            entry["translation"] = translate_text(row["detail"], target)
        entries.append(entry)
    return entries


def _keys(messages: list[Record]) -> list[str]:
    # Compare JSON values exactly, including distinctions like true versus 1.
    return [json.dumps(m, sort_keys=True, ensure_ascii=False) for m in messages]


def _changes(original: list[Record], final: list[Record]) -> list[Record]:
    """Anchor on identical messages with one-based positions on each side."""
    changes = []
    matcher = SequenceMatcher(None, _keys(original), _keys(final), autojunk=False)
    for op, a, b, c, d in matcher.get_opcodes():
        if op == "equal":
            continue
        # If an insertion touches an edit, align the unmatched span by sender.
        # This keeps e.g. a new system message separate from a rewritten user turn.
        roles = SequenceMatcher(
            None,
            [m["role"] for m in original[a:b]],
            [m["role"] for m in final[c:d]],
            autojunk=False,
        )
        for _, i, j, k, end in roles.get_opcodes():
            left = range(a + i + 1, a + j + 1)
            right = range(c + k + 1, c + end + 1)
            for before, after in zip_longest(left, right):
                kind = "added" if before is None else "removed" if after is None else "modified"
                changes.append({"op": kind, "before": before, "after": after})
    return changes


def _requests(path: Path) -> tuple[list[Record], list[Record] | None]:
    data = _decode(path.read_text(encoding="utf-8-sig"))
    guard = Redactor()
    paired = "req_json" in data or "final_json" in data
    if paired and ("messages" in data or not {"req_json", "final_json"} <= data.keys()):
        raise ValueError("expected both req_json and final_json or one messages request")
    try:
        original = _messages(data["req_json"] if paired else data, guard)
        final = _messages(data["final_json"], guard) if paired else None
        return original, final
    except RecursionError:
        raise ValueError("context nesting too deep") from None


def extract_edit(path: Path) -> tuple[str, str]:
    """Take a literal wording pair only from an isolated edit of the last user message."""
    original, final = _requests(path)
    if final is None or len(original) != len(final) or original[-1]["role"] != "user":
        raise ValueError("expected a pair differing only in the last user message")
    before, after = original[-1]["content"], final[-1].get("content")
    if not (
        isinstance(before, str)
        and isinstance(after, str)
        and before.strip()
        and after.strip()
        and before != after
    ):
        raise ValueError("expected two distinct non-empty user texts")
    expected = [*original[:-1], {**original[-1], "content": after}]
    if _keys(expected) != _keys(final):
        raise ValueError("only the last user message text may change")
    return before, after


def review_file(path: Path, target: str | None = None) -> dict[str, Any]:
    """Accept a messages request or PromptGate req_json/final_json object or string pair.

    Only messages are compared. Headers and request metadata stay outside the report.
    The original text is retained. Translation is a reading aid, never used for comparison.
    """
    if target is not None and target not in TARGETS:
        raise ValueError("translation target must be 中文 or English")
    original, final = _requests(path)
    return {
        "mode": "comparison" if final is not None else "single",
        "translation_target": target,
        "original": _describe(original, target),
        "final": _describe(final, target) if final is not None else None,
        "changes": _changes(original, final) if final is not None else [],
    }
