import asyncio
import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import httpx
import pytest
from pydantic import ValidationError

from shiftprobe import report
from shiftprobe.engine import run
from shiftprobe.providers import open_provider
from shiftprobe.schema import ProviderConfig


@pytest.mark.parametrize(
    "base_url",
    [
        "https://u:p@example.org",
        "ftp://localhost",
        "https://host?key=bad",
        "http://host/#token",
        "//no-scheme",
        "https://host:99999",
    ],
)
def test_no_auth_in_base_url(base_url):
    with pytest.raises(ValidationError):
        ProviderConfig(kind="openai", model="x", base_url=base_url)


@pytest.mark.parametrize("kind", ["openai", "ollama"])
def test_local_http_round_trip(kind, exp, samples, db):
    requests = []

    class Local(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, payload, self.headers.get("Authorization")))
            if kind == "openai":
                body = {
                    "model": "local-returned",
                    "system_fingerprint": "test-version",
                    "choices": [{"message": {"content": "是"}}],
                    "usage": {"prompt_tokens": 7, "completion_tokens": 1, "total_tokens": 8},
                }
            else:
                body = {
                    "model": "local-returned",
                    "done": True,
                    "message": {"content": "是"},
                    "prompt_eval_count": 7,
                    "eval_count": 1,
                }
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Local) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            base_url = f"http://127.0.0.1:{server.server_port}/custom/"
            cfg = exp.model_copy(
                update={"provider": ProviderConfig(kind=kind, base_url=base_url, model="local")}
            )
            rid = asyncio.run(run(cfg, samples[:1], db, allow_network=True))
        finally:
            server.shutdown()
            thread.join(timeout=2)
    assert db.run(rid)["status"] == "completed"
    assert len(requests) == 5
    for path, body, auth in requests:
        assert path == ("/custom/chat/completions" if kind == "openai" else "/custom/api/chat")
        assert set(body) == {"model", "stream", "messages"}
        assert auth is None and body["model"] == "local" and body["stream"] is False
        assert all(set(message) == {"role", "content"} for message in body["messages"])
    assert report.build(db, rid)["known_total_tokens"] == 40
    for call in db.rows("calls", rid):
        assert (call["input_tokens"], call["output_tokens"], call["total_tokens"]) == (7, 1, 8)
        assert call["returned_model"] == "local-returned"
        assert call["returned_version"] == ("test-version" if kind == "openai" else None)


def with_stub(config, samples, db, handler):
    async def test():
        async with open_provider(
            config.provider, allow_network=True, transport=httpx.MockTransport(handler)
        ) as adapter:
            return await run(config, samples[:1], db, provider=adapter)

    return asyncio.run(test())


@pytest.mark.parametrize(
    ("status", "expected_count"), [(401, 1), (400, 1), (429, 2), (500, 2), (302, 1)]
)
def test_retry_accounting(status, expected_count, exp, samples, db):
    def handler(request):
        return httpx.Response(
            status, text="do not save me", headers={"Location": "https://example.invalid"}
        )

    cfg = exp.model_copy(
        update={"provider": ProviderConfig(kind="ollama", model="local", retries=1)}
    )
    rid = with_stub(cfg, samples, db, handler)
    assert [c["error"] for c in db.rows("calls", rid)] == [f"http_{status}"] * expected_count
    assert "do not save me" not in "\n".join(db.db.iterdump())


def test_bad_response_and_missing_usage(exp, samples, db):
    cfg = exp.model_copy(update={"provider": ProviderConfig(kind="ollama", model="local")})
    rid = with_stub(cfg, samples, db, lambda r: httpx.Response(200, json={"error": "private"}))
    assert db.rows("calls", rid)[0]["error"] == "invalid_response"
    rid = with_stub(
        cfg, samples, db, lambda r: httpx.Response(200, json={"message": {"content": "是"}})
    )
    assert db.run(rid)["status"] == "completed"
    assert report.build(db, rid)["known_total_tokens"] is None


def test_credential_is_not_stored_or_logged(exp, samples, db, monkeypatch, caplog, tmp_path):
    caplog.set_level(logging.DEBUG)
    secret = "synthetic-test-credential-2048"
    monkeypatch.setenv("CUSTOM_TEST_KEY", secret)
    cfg = exp.model_copy(
        update={
            "provider": ProviderConfig(
                kind="openai",
                model="m",
                api_key_env="CUSTOM_TEST_KEY",
                base_url="https://example.invalid/v1",
            )
        }
    )
    headers = []

    def handler(request):
        headers.append(request.headers.get("Authorization"))
        if len(headers) == 1:
            return httpx.Response(503, text="Authorization: Bearer " + secret)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Bearer " + secret}}],
                "model": secret,
                "system_fingerprint": secret,
            },
        )

    rid = with_stub(cfg, samples, db, handler)
    assert headers == ["Bearer " + secret] * 6
    assert db.run(rid)["status"] == "completed"
    assert report.build(db, rid)["metrics"]["undetermined_rate"]["value"] == 1
    assert report.build(db, rid)["metrics"]["calls"]["value"] == 6
    report.export(report.build(db, rid), tmp_path / "reports")
    assert secret not in caplog.text
    assert secret not in "\n".join(db.db.iterdump())
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert secret.encode() not in path.read_bytes()


def test_credentials_in_prompt_blocked_before_call(exp, db, samples):
    for prompt in (
        "Authorization: Bearer fake",
        "sk-sampletestonly",
        "Cookie: session=TEST",
        "api_key=abc",
        "https://user:pw@example.test",
    ):
        cfg = exp.model_copy(update={"system": prompt})
        with pytest.raises(ValueError, match="sensitive"):
            asyncio.run(run(cfg, samples, db))
    assert db.db.execute("SELECT count(*) FROM runs").fetchone()[0] == 0


def test_explicit_network_and_missing_key(exp, samples, db, monkeypatch):
    monkeypatch.delenv("UNSET_API_KEY", raising=False)
    cfg = exp.model_copy(
        update={
            "provider": ProviderConfig(
                kind="openai",
                model="m",
                base_url="https://example.invalid/v1",
                api_key_env="UNSET_API_KEY",
            )
        }
    )
    with pytest.raises(ValueError, match="not authorized"):
        asyncio.run(run(cfg, samples, db))
    with pytest.raises(ValueError, match="missing API"):
        asyncio.run(run(cfg, samples, db, allow_network=True))


def test_response_cookies_do_not_cross_branches(exp, samples, db):
    cfg = exp.model_copy(update={"provider": ProviderConfig(kind="ollama", model="local")})
    cookies = []

    def handler(request):
        cookies.append(request.headers.get("cookie"))
        return httpx.Response(
            200, json={"message": {"content": "是"}}, headers={"Set-Cookie": "history=one; Path=/"}
        )

    rid = with_stub(cfg, samples, db, handler)
    assert db.run(rid)["status"] == "completed"
    assert cookies == [None] * 5
