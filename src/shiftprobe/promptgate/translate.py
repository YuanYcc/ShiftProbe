"""上下文翻译（本地离线词典）：把全屏查看里的原文译成目标语言（中文 / English）。

- **完全本地**：不联网、不走 API、不消耗任何上游额度；词表在 `translate_data.py` 里，随程序打包。
- 词典式直译：短语优先、单词其次（带常见词形还原），代码块 / 行内代码 / 标签 / URL / 路径 / 变量名 /
  命令行参数 / 数字一律原样保留；不保证整句语序通顺（界面标注「本地词典」）。
- 源于 PromptGate v2.5 gateway/translate.py。仅用于阅读，原文及模型输入保持不变。
- 纯逻辑，不依赖 Qt，方便单测。
"""

import re
from collections.abc import Callable

from .glossary import evidence_gloss
from .translate_data import EN_PHRASES, EN_WORDS, ZH_EN

TARGETS = ("中文", "English")
MAX_CHARS = 2400


class TranslateError(RuntimeError):
    pass


def target_name(target: str) -> str:
    return "简体中文" if target == "中文" else "English"


def needs_translation(text: str, target: str = "中文") -> bool:
    """纯中文译成中文（或纯英文译成英文）没意义，直接跳过；其余交给本地词典。"""
    t = text or ""
    if not t.strip():
        return False
    if target == "中文":
        return bool(re.search(r"[A-Za-z]{2,}", t))
    return bool(re.search(r"[\u4e00-\u9fff]", t))


# ------------------------------------------------------------------ 切块（进度提示用）
def _hard_split(s: str, max_chars: int) -> list[str]:
    # Keep a protected token whole if a hard split would bisect it.
    parts = []
    start = 0
    while start < len(s):
        end = min(start + max_chars, len(s))
        pos = s.rfind("\ue000", start, end)
        if pos > start:
            mark = _MARK_RE.match(s, pos)
            if mark and end < mark.end():
                end = pos
        parts.append(s[start:end])
        start = end
    return parts


def _split_para(para: str, max_chars: int) -> list[str]:
    """超长段落：按句子切开，再把相邻短句并回接近 max_chars（减少块数）。"""
    if len(para) <= max_chars:
        return [para]
    raw = []
    for piece in re.split(r"(?<=[。！？!?.;；\n])", para):
        if not piece:
            continue
        if len(piece) > max_chars:
            raw.extend(_hard_split(piece, max_chars))
        else:
            raw.append(piece)
    merged: list[str] = []
    for p in raw:
        if merged and len(merged[-1]) + len(p) <= max_chars:
            merged[-1] += p
        else:
            merged.append(p)
    return merged


def chunk_text(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    """按段落切块，每块不超过 max_chars；空白文本返回 []。"""
    text = text or ""
    if not text.strip():
        return []
    max_chars = max(1, int(max_chars))
    if len(text) <= max_chars:
        return [text]
    chunks, cur = [], ""
    for para in text.splitlines(keepends=True):
        for piece in _split_para(para, max_chars):
            if cur and len(cur) + len(piece) > max_chars:
                chunks.append(cur)
                cur = ""
            cur += piece
    if cur:
        chunks.append(cur)
    return chunks


# ------------------------------------------------------------------ 原样保留的片段
# 代码块 / 行内代码 / 标签 / URL / 路径 / 文件名 / 命令行参数 / 标识符 / 长十六进制 / 邮箱 / 小数版本号
_PROTECT_RE = re.compile(
    r"\ue000\d+\ue001"
    r"|```.*?```"
    r"|`[^`\n]+`"
    r"|</?[A-Za-z][^>\n]{0,300}>"
    r"|https?://[^\s<>\"')]+"
    r"|\b[A-Za-z]:[\\/][^\s\"'<>]+"
    r"|(?<![A-Za-z0-9])/(?:[\w.\-]+/)+[\w.\-]*"
    r"|\b[\w\-]+\.(?:py|js|ts|json|md|txt|png|jpg|jpeg|gif|exe|db|html|css|yml|yaml|toml|ini|log|zip|sh|bat|ps1|csv|xlsx|docx|pdf)\b"
    r"|(?<![A-Za-z0-9_])--?[A-Za-z][\w\-]*"
    r"|\b[A-Za-z0-9_]+_[A-Za-z0-9_]+\b"
    r"|\b[a-z]+(?:[A-Z][a-z0-9]+)+\b"
    r"|\b[0-9a-fA-F]{8,}\b"
    r"|\b\w+@\w+\.\w+\b"
    r"|\b[A-Za-z]?\d+(?:\.\d+)+\b",
    re.DOTALL,
)
_MARK_RE = re.compile("\ue000(\\d+)\ue001")


def _protect(text: str) -> tuple[str, list[str]]:
    saved: list[str] = []

    def repl(m: re.Match[str]) -> str:
        saved.append(m.group(0))
        return f"\ue000{len(saved) - 1}\ue001"

    return _PROTECT_RE.sub(repl, text), saved


def _restore(text: str, saved: list[str]) -> str:
    def repl(m: re.Match[str]) -> str:
        i = int(m.group(1))
        return saved[i] if 0 <= i < len(saved) else m.group(0)

    return _MARK_RE.sub(repl, text)


# ------------------------------------------------------------------ 英文 → 中文
_EN_TOK_RE = re.compile(
    r"\ue000\d+\ue001|[A-Za-z]+(?:['’\-][A-Za-z]+)*|\d+(?:[.,:/]\d+)*|\s+|.", re.DOTALL
)
_MAX_EN_PHRASE_WORDS = max(len(k.split()) for k in EN_PHRASES if " " in k) if EN_PHRASES else 2

_EN_PUNCT_ZH = {
    ",": "，",
    ".": "。",
    "?": "？",
    "!": "！",
    ":": "：",
    ";": "；",
    "(": "（",
    ")": "）",
}
_ZH_LINE_RE = re.compile(r"^(\s*(?:#{1,6}\s+|[-*+•]\s+|\d+[.)]\s+|>\s+)?)(.*?)([ \t]*)$", re.DOTALL)


def _is_cjk(ch: str) -> bool:
    return "\u4e00" <= ch <= "\u9fff"


def _en_lookup_word(raw: str) -> str:
    w = raw.lower().replace("’", "'")
    norm = w.replace("-", " ")
    if norm != w and norm in EN_PHRASES:
        return EN_PHRASES[norm]
    if w in EN_WORDS:
        return EN_WORDS[w]
    if w.endswith("'s") and len(w) > 3:
        base = _en_lookup_word(w[:-2])
        return (base + "的") if base else ""
    bases = []
    if w.endswith("ies") and len(w) > 4:
        bases.append(w[:-3] + "y")
    if w.endswith("ing") and len(w) > 4:
        stem = w[:-3]
        bases.extend([stem, stem + "e"])
        if len(stem) > 2 and stem[-1] == stem[-2]:
            bases.append(stem[:-1])
    if w.endswith("ed") and len(w) > 3:
        stem = w[:-2]
        bases.extend([stem, stem + "e"])
        if len(stem) > 2 and stem[-1] == stem[-2]:
            bases.append(stem[:-1])
    if w.endswith("es") and len(w) > 3:
        bases.append(w[:-2])
    if w.endswith("s") and not w.endswith("ss") and len(w) > 2:
        bases.append(w[:-1])
    if w.endswith("ly") and len(w) > 3:
        bases.append(w[:-2])
    if w.endswith("est") and len(w) > 4:
        bases.append(w[:-3])
    if w.endswith("er") and len(w) > 3:
        bases.append(w[:-2])
    for b in bases:
        if b in EN_WORDS:
            return EN_WORDS[b]
    return ""


def _en_tokens(core: str) -> list[tuple[str, str, str]]:
    toks = []
    for m in _EN_TOK_RE.finditer(core):
        s = m.group(0)
        if s.startswith("\ue000"):
            toks.append(("mark", s, ""))
        elif s[0].isalpha():
            toks.append(("word", s, s.lower().replace("’", "'").replace("-", " ")))
        elif s.isspace():
            toks.append(("space", s, ""))
        elif s[0].isdigit():
            toks.append(("num", s, ""))
        else:
            toks.append(("punct", s, ""))
    return toks


def _en_to_zh_tokens(toks: list[tuple[str, str, str]]) -> list[tuple[str, str]]:
    out = []
    i, n = 0, len(toks)
    while i < n:
        kind, raw, norm = toks[i]
        if kind == "word":
            cand = [(i, norm)]
            j = i + 1
            while (
                j + 1 < n
                and toks[j][0] == "space"
                and toks[j + 1][0] == "word"
                and len(cand) < _MAX_EN_PHRASE_WORDS
            ):
                cand.append((j + 1, toks[j + 1][2]))
                j += 2
            matched = False
            for k in range(len(cand), 1, -1):
                phrase = " ".join(w for _, w in cand[:k])
                if phrase in EN_PHRASES:
                    out.append(("zh", EN_PHRASES[phrase]))
                    i = cand[k - 1][0] + 1
                    matched = True
                    break
            if matched:
                continue
            zh = _en_lookup_word(raw)
            if zh == "(drop)":
                out.append(("drop", ""))
            elif zh:
                out.append(("zh", zh))
            else:
                out.append(("ascii", raw))
            i += 1
            continue
        if kind == "space":
            out.append(("space", raw))
        elif kind == "punct":
            out.append(("punct", raw))
        else:  # num / mark
            out.append(("ascii", raw))
        i += 1
    return out


_NO_PRE_SPACE = set(" \n（(《「“【，。、；：？！）】」》…—")


def _compose_zh(toks: list[tuple[str, str]]) -> str:
    out = ""
    pending = False
    last_latin = False
    for kind, text in toks:
        if kind == "drop":
            continue
        if kind == "space":
            pending = True
            continue
        if kind == "punct":
            out += _EN_PUNCT_ZH.get(text, text)
            pending = False
            last_latin = False
            continue
        if kind == "zh":
            if out and last_latin and out[-1] not in _NO_PRE_SPACE:
                out += " "
            out += text
            pending = False
            last_latin = False
            continue
        # 保留的英文 / 数字 / 占位（mark）
        if out and (pending or _is_cjk(out[-1])) and out[-1] not in _NO_PRE_SPACE:
            out += " "
        out += text
        pending = False
        last_latin = True
    return out.strip()


def _en_line(line: str) -> str:
    m = _ZH_LINE_RE.match(line)
    if not m:
        return line
    prefix, core, trail = m.groups()
    if not core:
        return line
    toks = _en_tokens(core)
    if not any(k == "word" for k, _, _ in toks):
        return line
    return prefix + _compose_zh(_en_to_zh_tokens(toks)) + trail


# ------------------------------------------------------------------ 中文 → 英文
_ZH_TOK_RE = re.compile(
    r"\ue000\d+\ue001|[A-Za-z]+(?:['’\-][A-Za-z]+)*|\d+(?:[.,:/]\d+)*|\s+|[\u4e00-\u9fff]+|.",
    re.DOTALL,
)
_ZH_MAX_KEY = max((len(k) for k in ZH_EN), default=1)
_ZH_EMPTY = {"(of)", "(done)", "(plural)", ""}
_ZH_PUNCT_EN = {
    "，": ",",
    "。": ".",
    "、": ",",
    "；": ";",
    "：": ":",
    "？": "?",
    "！": "!",
    "（": " (",
    "）": ")",
    "【": " [",
    "】": "]",
    "「": ' "',
    "」": '"',
    "《": ' "',
    "》": '"',
    "…": "...",
    "—": " - ",
    "～": "~",
}
_EN_LINE_RE = re.compile(r"^(\s*(?:#{1,6}\s+|[-*+•]\s+|\d+[.)]\s+|>\s+)?)(.*?)([ \t]*)$", re.DOTALL)


def _zh_segment(run: str) -> list[tuple[str, str]]:
    """最长匹配 ZH_EN；连续认不出的汉字并成一块原样保留（不再逐字拆成 卡 一 will 儿）。"""
    toks = []
    i, n = 0, len(run)
    buf = ""
    while i < n:
        hit = None
        for L in range(min(_ZH_MAX_KEY, n - i), 0, -1):
            sub = run[i : i + L]
            if sub in ZH_EN:
                hit = (sub, ZH_EN[sub])
                break
        if hit:
            if buf:
                toks.append(("cjk", buf))
                buf = ""
            g = hit[1]
            if g and g not in _ZH_EMPTY:
                toks.append(("en", g))
            i += len(hit[0])
        else:
            buf += run[i]
            i += 1
    if buf:
        toks.append(("cjk", buf))
    return toks


def _compose_en(pieces: list[tuple[str, str]]) -> str:
    out = ""
    for kind, text in pieces:
        if kind == "space":
            continue
        if kind == "punct":
            t = _ZH_PUNCT_EN.get(text, text)
            if t.startswith(" ") and out and not out.endswith(" "):
                out += " "
            out += t
            continue
        if kind == "mark":
            out += text
            continue
        if out and not out.endswith((" ", "(", "[", '"', "/", "-")):
            out += " "
        out += text
    out = re.sub(r" +([,.;:?!)\]])", r"\1", out)
    out = re.sub(r"\( +", "(", out)
    out = re.sub(r" {2,}", " ", out).strip()
    if out:
        out = out[0].upper() + out[1:]
        out = re.sub(r"\bi\b", "I", out)
    return out


def _zh_line(line: str) -> str:
    m = _EN_LINE_RE.match(line)
    if not m:
        return line
    prefix, core, trail = m.groups()
    if not core or not re.search(r"[\u4e00-\u9fff]", core):
        return line
    pieces = []
    for tok in _ZH_TOK_RE.finditer(core):
        s = tok.group(0)
        if s.startswith("\ue000"):
            pieces.append(("mark", s))
        elif s.isspace():
            pieces.append(("space", s))
        elif "\u4e00" <= s[0] <= "\u9fff":
            pieces.extend(_zh_segment(s))
        elif s in _ZH_PUNCT_EN:
            pieces.append(("punct", s))
        elif s[0].isalpha() or s[0].isdigit():
            pieces.append(("ascii", s))
        else:
            pieces.append(("punct", s))
    return prefix + _compose_en(pieces) + trail


# ------------------------------------------------------------------ 对外接口
def _translate_chunk(chunk: str, target: str) -> str:
    if not chunk.strip():
        return chunk
    line_translator = _en_line if target == "中文" else _zh_line
    return "\n".join(line_translator(ln) for ln in chunk.split("\n"))


def translate_text(
    text: str,
    target: str = "中文",
    progress: Callable[[int, int], object] | None = None,
    max_chars: int = MAX_CHARS,
) -> str:
    """把 text 本地翻译成 target（离线词典）；原文不改，结果给调用方缓存。progress(done, total) 报进度。"""
    src = text or ""
    if not src.strip():
        return ""
    if target not in TARGETS:
        raise TranslateError(f"不支持的译文语言：{target}")
    if not needs_translation(src, target):
        return src
    # Recognize exact evidence templates before the glossary treats a price as a version.
    if target == "English" and (gloss := evidence_gloss(src)) is not None:
        if progress:
            progress(1, 1)
        return gloss
    # Protect once before chunking, so even very long code blocks remain verbatim.
    protected, saved = _protect(src)
    chunks = chunk_text(protected, max(50, max_chars))
    total = len(chunks)
    out = []
    for i, ch in enumerate(chunks):
        if progress:
            progress(i, total)
        out.append(_translate_chunk(ch, target))
    if progress:
        progress(total, total)
    return _restore("".join(out), saved)
