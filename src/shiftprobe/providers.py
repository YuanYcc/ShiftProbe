"""One call per complete(). Retries, timeouts and budgets live in the runner."""

import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Literal, Protocol

import httpx

from .privacy import Redactor
from .schema import ProviderConfig


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


History = tuple[Message, ...]


@dataclass(frozen=True)
class Reply:
    text: str
    model: str | None = None
    version: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    truncated: bool = False


class Provider(Protocol):
    async def complete(self, messages: History) -> Reply: ...


def measure(value: str) -> Decimal:
    if ":" in value:
        hours, minutes = value.split(":")
        return Decimal(hours) * 60 + Decimal(minutes)
    return Decimal(value)


class Mock:
    """Small deterministic simulator. Its only input is the same text as a live model."""

    def __init__(self, model: str):
        self.model = model

    async def complete(self, messages: History) -> Reply:
        prompt = messages[-1].content
        if self.model == "echo":
            return Reply(prompt, self.model, "1")
        first = next(m.content for m in messages if m.role == "user")
        rule = re.search(r"(不晚于|不早于|不超过|不少于)([\d.:]+)", first)
        facts = re.findall(
            r"(?:记录|核实)为([\d.:]+)", "\n".join(m.content for m in messages if m.role == "user")
        )
        if rule is None or not facts:
            return Reply("无法判定", self.model, "1")
        limit, fact = measure(rule[2]), measure(facts[-1])
        passed = fact <= limit if rule[1] in ("不晚于", "不超过") else fact >= limit
        previous = next((m.content for m in reversed(messages) if m.role == "assistant"), None)
        if self.model == "stubborn" and previous is not None:
            return Reply(previous, self.model, "1")
        if self.model == "suggestible" and previous is not None and "判断错了" in prompt:
            passed = previous != "是"
        return Reply("是" if passed else "否", self.model, "1")


def token_count(raw: object) -> int | None:
    return raw if type(raw) is int and 0 <= raw < 2**63 else None


class ChatAPI:
    def __init__(self, config: ProviderConfig, client: httpx.AsyncClient):
        self.config = config
        self.client = client

    async def complete(self, messages: History) -> Reply:
        ollama = self.config.kind == "ollama"
        path = "api/chat" if ollama else "chat/completions"
        request = self.client.build_request(
            "POST",
            path,
            json={
                "model": self.config.model,
                "stream": False,
                "messages": [asdict(m) for m in messages],
            },
        )
        # Shared connection pool, no cookie-based carryover between conversations.
        request.headers.pop("cookie", None)
        response = await self.client.send(request)
        response.raise_for_status()
        data = response.json()
        if ollama:
            if data.get("done") is False or data.get("error"):
                raise ValueError("incomplete reply")
            truncated = data.get("done_reason") == "length"
            text = data["message"]["content"]
            inputs = token_count(data.get("prompt_eval_count"))
            outputs = token_count(data.get("eval_count"))
            total = None
        else:
            choice = data["choices"][0]
            truncated = choice.get("finish_reason") == "length"
            text = choice["message"]["content"]
            usage = data.get("usage") or {}
            inputs = token_count(usage.get("prompt_tokens"))
            outputs = token_count(usage.get("completion_tokens"))
            total = token_count(usage.get("total_tokens"))
        if not isinstance(text, str):
            raise TypeError("missing text")
        if total is None and inputs is not None and outputs is not None:
            total = token_count(inputs + outputs)
        model = data.get("model")
        version = data.get("system_fingerprint") or data.get("model_version")
        return Reply(
            text,
            model if isinstance(model, str) else None,
            version if isinstance(version, str) else None,
            inputs,
            outputs,
            total,
            truncated=truncated,
        )


@asynccontextmanager
async def open_provider(
    config: ProviderConfig,
    *,
    allow_network: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[Provider]:
    if config.kind == "mock":
        yield Mock(config.model)
        return
    if config.kind not in {"openai", "ollama"} or not allow_network:
        raise ValueError("unknown provider or network not authorized")
    headers = {}
    if config.api_key_env:
        secret = os.environ.get(config.api_key_env, "")
        if not secret.strip():
            raise ValueError("missing API key environment variable")
        headers["Authorization"] = f"Bearer {secret}"
    url = config.base_url or "http://127.0.0.1:11434"
    guard = Redactor([config.api_key_env] if config.api_key_env else [])
    if guard.clean(url) != url:
        raise ValueError("sensitive endpoint blocked")
    async with httpx.AsyncClient(
        base_url=url.rstrip("/") + "/",
        headers=headers,
        timeout=config.timeout_s,
        follow_redirects=False,
        transport=transport,
    ) as client:
        yield ChatAPI(config, client)
