"""Message classification for offline inspection, adapted from PromptGate v2.5 gateway/ctxfmt.py.

Roles, labels and colors follow the submitted context viewer. Classification
is heuristic and only intended for display. It does not infer model behavior.
"""

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

from .rules import Record, message_text

# kind -> (标签, 前景色, 浅底色)
KIND_STYLE = {
    "system": ("系统提示", "#6B46C1", "#F1EBFC"),
    "user.query": ("用户提问", "#1D6FE0", "#E7F0FE"),
    "user.context": ("用户上下文", "#2F6F8F", "#E8F2F7"),
    "user.summary": ("前情提要", "#0E8A8A", "#E2F4F3"),
    "user.meta": ("时间与面板", "#64748B", "#EEF1F5"),
    "user.plain": ("用户消息", "#1D6FE0", "#E7F0FE"),
    "assistant.text": ("模型回复", "#0E7C66", "#E1F3EE"),
    "assistant.tool": ("工具调用", "#B45309", "#FDF0DF"),
    "assistant.empty": ("模型（无正文）", "#94A3B8", "#F1F3F5"),
    "tool.cmd": ("命令输出", "#C2410C", "#FDEDE3"),
    "tool.read": ("读取文件", "#4D7C0F", "#EDF6DE"),
    "tool.edit": ("修改文件", "#0F766E", "#E0F3F0"),
    "tool.write": ("新建文件", "#0F766E", "#E0F3F0"),
    "tool.search": ("搜索命中", "#7C3AED", "#F2ECFE"),
    "tool.image": ("图片", "#BE185D", "#FCE6F0"),
    "tool.persisted": ("超长输出", "#64748B", "#EEF1F5"),
    "tool.other": ("工具结果", "#64748B", "#EEF1F5"),
    "other": ("其他", "#64748B", "#EEF1F5"),
}

# 全屏查看的划分规则：每次请求 = 一个「上下文部分」，不同部分用不同底色区分（按顺序循环取用）
# (浅底色, 强调色)
PART_STYLES = [
    ("#EEF4FF", "#3B6FD9"),  # 蓝
    ("#EAF7F0", "#1F8A5B"),  # 绿
    ("#FFF4E3", "#C27A12"),  # 琥珀
    ("#F3EEFF", "#7A4FD6"),  # 紫
    ("#FDEBF2", "#C2417A"),  # 玫瑰
    ("#E8F6FB", "#1F86A8"),  # 青
    ("#F5F8E6", "#6B8E1F"),  # 黄绿
    ("#FFF0E8", "#C45B2A"),  # 橙
    ("#EEF1F7", "#5B6B82"),  # 石板
    ("#F7EEF8", "#9650A3"),  # 梅
]


def part_style(index: int) -> Record:
    """第 index 个上下文部分（按传入顺序，0 起）的底色与强调色；相邻部分必不同，超过一轮循环。"""
    i = max(0, int(index))
    bg, accent = PART_STYLES[i % len(PART_STYLES)]
    return {"index": i, "bg": bg, "accent": accent, "label": f"部分 {i + 1}"}


REMINDER_LABELS = {
    "user-context": "身份与上下文",
    "compact-summary": "前情提要",
    "additional-data": "时间与面板",
}

# user-context 注入块里固定出现的子段（按出现顺序挑）
CONTEXT_SECTIONS = [
    ("user_info", "用户信息"),
    ("identity_context", "身份"),
    ("SOUL.md", "SOUL"),
    ("USER.md", "USER"),
    ("memory_system", "长期记忆"),
    ("project_context", "项目"),
    ("connector-status", "连接器"),
    ("craft_mode", "模式"),
]

_REMINDER_RE = re.compile(r"<system-reminder\b([^>]*)>(.*?)</system-reminder>", re.DOTALL)
_USER_QUERY_RE = re.compile(r"<user_query\b[^>]*>(.*?)</user_query>", re.DOTALL)
_ROLE_ATTR_RE = re.compile(r'data-role="([^"]+)"')
_LINE_NO_RE = re.compile(r"^[ \t]*(\d+)→", re.MULTILINE)


# ------------------------------------------------------------------ 文本工具
def user_query_text(text: str) -> str:
    """最后一条 <user_query> 的正文（WorkBuddy 把真实提问包在这里）。"""
    if not text:
        return ""
    found = [q.strip() for q in _USER_QUERY_RE.findall(strip_reminders(text)) if q.strip()]
    return found[-1] if found else ""


def strip_reminders(text: str) -> str:
    """去掉 <system-reminder>…</system-reminder> 注入块，剩下的才是用户自己写的话。"""
    if not text:
        return ""
    return _REMINDER_RE.sub("", text).strip()


def query_of(text: str) -> str:
    """一句话摘要用：优先真实提问，其次去掉注入块后的正文。"""
    q = user_query_text(text or "")
    if q:
        return q
    return strip_reminders(text or "")


def _one_line(s: str, n: int = 64) -> str:
    s = re.sub(r"\s+", " ", (s or "")).strip()
    return (s[: n - 1] + "…") if len(s) > n else s


def split_user_blocks(text: str) -> list[Record]:
    """按出现顺序切出用户消息里的各块：注入块 / 真实提问 / 裸文本。"""
    text = text or ""
    blocks: list[Record] = []
    spans = []
    for m in _REMINDER_RE.finditer(text):
        rm = _ROLE_ATTR_RE.search(m.group(1))
        role = rm.group(1) if rm else "other"
        body = m.group(2).strip()
        blocks.append(
            {
                "key": "reminder:" + role,
                "label": REMINDER_LABELS.get(role, "提醒 · " + role),
                "chars": len(body),
                "pos": m.start(),
                "text": body,
            }
        )
        spans.append((m.start(), m.end()))
    reminders = iter(spans.copy())
    span = next(reminders, None)
    for m in _USER_QUERY_RE.finditer(text):
        while span and span[1] <= m.start():
            span = next(reminders, None)
        if span and span[0] <= m.start():
            continue
        body = m.group(1).strip()
        blocks.append(
            {
                "key": "user_query",
                "label": "真实提问",
                "chars": len(body),
                "pos": m.start(),
                "text": body,
            }
        )
        spans.append((m.start(), m.end()))
    spans.sort()
    cursor = 0
    for a, b in spans + [(len(text), len(text))]:
        if a > cursor:
            seg = text[cursor:a].strip()
            if seg:
                blocks.append(
                    {"key": "plain", "label": "正文", "chars": len(seg), "pos": cursor, "text": seg}
                )
        cursor = max(cursor, b)
    blocks.sort(key=lambda x: x["pos"])
    for block in blocks:
        block.pop("pos", None)
    return blocks


def context_sections(text: str) -> list[str]:
    """user-context 注入块里出现了哪些固定子段。"""
    return [label for key, label in CONTEXT_SECTIONS if key in (text or "")]


# ------------------------------------------------------------------ 工具参数摘要
def _tool_args_brief(name: str, args: Any) -> str:
    try:
        a = json.loads(args) if isinstance(args, str) and args.strip() else (args or {})
    except (ValueError, TypeError, RecursionError):
        a = None
    if isinstance(a, dict):
        for k in (
            "command",
            "cmd",
            "file_path",
            "path",
            "pattern",
            "query",
            "task_id",
            "files",
            "url",
        ):
            v = a.get(k)
            if isinstance(v, str) and v.strip():
                return _one_line(v, 60)
            if isinstance(v, list) and v:
                return _one_line(", ".join(str(x) for x in v), 60)
    return _one_line(str(args or ""), 60)


def _classify_tool(text: str, name: str) -> tuple[str, str, str]:
    """返回 (kind, headline, preview)。"""
    s = (text or "").lstrip()
    nm = name or "工具"
    if s.startswith("<persisted-output>"):
        m = re.search(r"Output too large \(([^)]+)\)", s)
        p = re.search(r"Full output saved to:\s*(\S+)", s)
        return (
            "tool.persisted",
            f"{nm} · 超长输出 {m.group(1) if m else '?'}",
            "完整输出已落盘：" + _one_line(p.group(1) if p else "", 60),
        )
    if s.startswith(("Stdout:", "Stderr:")):
        code = re.search(r"Exit Code:\s*(-?\d+)", s)
        body = re.sub(r"^(Stdout|Stderr):[ \t]*", "", s, flags=re.MULTILINE)
        first = ""
        for ln in body.splitlines():
            t = ln.strip()
            if not t or t in ("(empty)", "Signal: (none)"):
                continue
            if t.startswith(("Exit Code:", "Signal:", "Status:", "Shell ID:", "Reason:")):
                break
            first = t
            break
        tail = f" · 退出码 {code.group(1)}" if code else ""
        return "tool.cmd", f"{nm} · 命令输出{tail}", _one_line(first or "（无输出）", 64)
    for pre, kind, lab in (
        ("Successfully edited file:", "tool.edit", "已修改"),
        ("Successfully created and wrote to new file:", "tool.write", "已新建"),
        ("Successfully created", "tool.write", "已新建"),
        ("Successfully wrote", "tool.edit", "已写入"),
    ):
        if s.startswith(pre):
            path = s[len(pre) :].strip().partition("\n")[0]
            return kind, f"{nm} · {lab}", _one_line(path, 64)
    if s.startswith("[{"):
        try:
            arr = json.loads(s)
            txt = " ".join(str(x.get("text", "")) for x in arr if isinstance(x, dict))
        except (ValueError, TypeError, RecursionError):
            arr, txt = None, s
        if "[Image" in txt or "image/" in txt:
            m = re.search(r"\[Image[^\]]*\]", txt)
            return "tool.image", f"{nm} · 图片", _one_line(m.group(0) if m else txt, 64)
        if (
            isinstance(arr, list)
            and arr
            and all(
                isinstance(x, dict) and ("file" in x or "line" in x or "path" in x) for x in arr
            )
        ):
            x0 = arr[0]
            where = str(x0.get("file") or x0.get("path") or "")
            if x0.get("line") not in (None, ""):
                where += ":" + str(x0.get("line"))
            first = (where + " " + str(x0.get("text") or "")).strip()
            return (
                "tool.search",
                f"{nm} · 搜索命中 {len(arr)} 条",
                _one_line(first or "（没有命中）", 64),
            )
        return "tool.other", f"{nm} · 结果", _one_line(txt, 64)
    if s.startswith("["):
        try:
            arr = json.loads(s)
            if isinstance(arr, list):
                return (
                    "tool.search",
                    f"{nm} · 搜索命中 {len(arr)} 条",
                    _one_line(str(arr[0]) if arr else "（没有命中）", 64),
                )
        except (ValueError, TypeError, RecursionError):
            return "tool.other", f"{nm} · 输出", _one_line(s, 64)
    lines = [ln for ln in s.splitlines() if ln.strip()]
    nums = _LINE_NO_RE.findall(s)
    if len(nums) >= 3 and len(nums) >= len(lines) * 0.6:
        first_txt = ""
        for ln in lines:
            m = _LINE_NO_RE.match(ln)
            if m:
                first_txt = ln[m.end() :].strip()
                if first_txt:
                    break
        return (
            "tool.read",
            f"{nm} · 文件片段 行 {nums[0]}–{nums[-1]}",
            _one_line(first_txt or s, 64),
        )
    return "tool.other", f"{nm} · 输出", _one_line(s, 64)


# ------------------------------------------------------------------ 单条 / 整组
def _finish(row: Record) -> Record:
    label, color, bg = KIND_STYLE.get(row["kind"], KIND_STYLE["other"])
    row["label"], row["color"], row["bg"] = label, color, bg
    row["size"] = f"{row['chars']:,} 字"
    return row


def classify_message(
    m: Mapping[str, Any], idx: int = 0, tool_names: Mapping[str, str] | None = None
) -> Record:
    """把一条消息归到固定形态，返回带颜色 / 摘要 / 分段 / 详情文本的字典。"""
    m = m if isinstance(m, Mapping) else {}
    role = m.get("role") or "?"
    raw = message_text(m)
    tool_names = tool_names or {}
    row: Record = {
        "idx": idx,
        "role": role,
        "chars": len(raw),
        "kind": "other",
        "headline": "",
        "preview": "",
        "blocks": [],
        "sections": [],
        "detail": raw,
        "tool_name": "",
        "color": "",
        "bg": "",
        "label": "",
        "size": "",
    }

    if role == "system":
        row["kind"] = "system"
        first = next((ln.strip() for ln in raw.splitlines() if ln.strip()), "")
        row["headline"] = "系统提示"
        row["preview"] = _one_line(first, 70)
        return _finish(row)

    if role == "user":
        blocks = split_user_blocks(raw)
        row["blocks"] = [
            {"key": b["key"], "label": b["label"], "chars": b["chars"]} for b in blocks
        ]
        keys = {b["key"] for b in blocks}
        q = user_query_text(raw)
        if q:
            kind = "user.query"
        elif "reminder:compact-summary" in keys:
            kind = "user.summary"
        elif "reminder:user-context" in keys:
            kind = "user.context"
        elif "reminder:additional-data" in keys:
            kind = "user.meta"
        else:
            kind = "user.plain"
        row["kind"] = kind
        for b in blocks:
            if b["key"] == "reminder:user-context":
                row["sections"] = context_sections(b.get("text", ""))
        if q:
            others = [b for b in blocks if b["key"] != "user_query"]
            row["headline"] = "真实提问" + (f" · 前面带 {len(others)} 块注入" if others else "")
            row["preview"] = _one_line(q, 70)
        elif blocks:
            if keys == {"plain"}:
                row["headline"] = "用户消息"
            else:
                row["headline"] = " + ".join(b["label"] for b in blocks[:3])
            body = ""
            for b in blocks:
                if b["key"] == "reminder:compact-summary":
                    body = b["text"]
                    break
            if not body:
                body = blocks[0]["text"]
            row["preview"] = _one_line(body, 70)
        else:
            row["headline"] = "用户消息"
            row["preview"] = _one_line(raw, 70)
        return _finish(row)

    if role == "assistant":
        tcs = m.get("tool_calls") or []
        if isinstance(tcs, list) and tcs:
            row["kind"] = "assistant.tool"
            parts, lines, names = [], [], []
            for tc in tcs:
                fn = tc.get("function") if isinstance(tc, dict) else None
                fn = fn if isinstance(fn, dict) else {}
                nm = str(fn.get("name") or "?")
                names.append(nm)
                args = fn.get("arguments") or ""
                parts.append(f"{nm} · {_tool_args_brief(nm, args)}")
                lines.append(f"工具调用：{nm}\n参数：{args}")
            extra = f" 等 {len(names)} 个" if len(names) > 3 else ""
            row["headline"] = "调用 " + " / ".join(names[:3]) + extra
            row["preview"] = _one_line("；".join(parts), 70)
            row["tool_name"] = names[0]
            body = raw.strip()
            row["detail"] = "\n\n".join(lines) + ("\n\n—— 正文 ——\n" + body if body else "")
            return _finish(row)
        row["kind"] = "assistant.text" if raw.strip() else "assistant.empty"
        row["headline"] = "模型回复" if raw.strip() else "模型（无正文）"
        row["preview"] = _one_line(raw, 70) or "（本轮没有正文）"
        return _finish(row)

    if role == "tool":
        nm = tool_names.get(str(m.get("tool_call_id") or ""), "")
        row["tool_name"] = nm
        k, headline, preview = _classify_tool(raw, nm)
        row["kind"], row["headline"], row["preview"] = k, headline, preview
        return _finish(row)

    row["headline"] = role
    row["preview"] = _one_line(raw, 70)
    return _finish(row)


def classify_messages(msgs: Iterable[Mapping[str, Any]] | None) -> list[Record]:
    """整组消息分类；先扫一遍 assistant.tool_calls 建 tool_call_id → 工具名 的映射。"""
    records = list(msgs or [])
    tool_names: dict[str, str] = {}
    for m in records:
        calls = m.get("tool_calls") if isinstance(m, Mapping) else None
        if not isinstance(calls, list):
            continue
        for tc in calls:
            if isinstance(tc, dict) and tc.get("id"):
                fn = tc.get("function")
                if isinstance(fn, dict):
                    tool_names[str(tc["id"])] = str(fn.get("name") or "")
    return [classify_message(m, i, tool_names) for i, m in enumerate(records)]


def info_line(row: Record) -> str:
    """详情区顶部的一行结构说明（纯文本）。"""
    bits = [row.get("label") or "", row.get("size") or ""]
    if row.get("blocks"):
        bits.append(" + ".join(f"{b['label']} {b['chars']:,}" for b in row["blocks"][:4]))
    if row.get("sections"):
        bits.append("含：" + " / ".join(row["sections"]))
    return "  ·  ".join(b for b in bits if b)


def preview_from_req(req_json: str) -> str:
    """列表预览用：最后一条用户消息里的真实提问（没有 <user_query> 就去掉注入块取正文）。"""
    try:
        req = json.loads(req_json or "{}")
    except (ValueError, TypeError, RecursionError):
        return ""
    msgs = req.get("messages") if isinstance(req, dict) else None
    if not isinstance(msgs, list):
        return ""
    for m in reversed(msgs):
        if isinstance(m, dict) and m.get("role") == "user":
            s = query_of(message_text(m)).replace("\n", " ").strip()
            if s:
                return s
    if msgs and isinstance(msgs[-1], dict):
        return message_text(msgs[-1]).replace("\n", " ").strip()
    return ""
