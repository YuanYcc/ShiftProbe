"""Minimize credential exposure at persistence and rendering boundaries."""

import os
import re
from collections.abc import Iterable

# Hide the whole credential, including quoted values and multi-part headers.
HEADER = re.compile(
    r"""(?i)(?:["']?(?:authorization|proxy-authorization|x-api-key|api[_-]?key|access[_-]?token|refresh[_-]?token|\btoken|\bsecret|client[_-]?secret|密码|passwd|password|cookie|set-cookie)["']?\s*[:=：]\s*|\b(?:basic|bearer)\s+)[^\r\n]*"""
)
TOKEN = re.compile(r"\bsk-[a-zA-Z0-9_-]{8,}")
USERINFO = re.compile(r"(https?://)[^/\s]+@", re.IGNORECASE)


class Redactor:
    def __init__(self, env_names: Iterable[str] = ()):
        names = set(env_names) | {"SHIFTPROBE_API_KEY", "OPENAI_API_KEY"}
        self.secrets = sorted(
            {os.environ[n] for n in names if os.environ.get(n)}, key=len, reverse=True
        )

    def clean(self, text: str) -> str:
        for secret in self.secrets:
            text = text.replace(secret, "[redacted]")
        text = TOKEN.sub("[redacted]", HEADER.sub("[redacted]", text))
        return USERINFO.sub(r"\1[redacted]@", text)

    def tree(self, item: object) -> object:
        if isinstance(item, str):
            return self.clean(item)
        if isinstance(item, (list, tuple)):
            return [self.tree(value) for value in item]
        if isinstance(item, dict):
            return {self.clean(k): self.tree(v) for k, v in item.items()}
        return item
