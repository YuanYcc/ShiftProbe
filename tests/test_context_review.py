"""Offline review of synthetic, explicitly selected PromptGate messages."""

import json
import socket
from pathlib import Path

import pytest

from shiftprobe.context_review import extract_edit, review_file

EXAMPLE = Path(__file__).parents[1] / "examples/context.json"


def write(tmp_path, value):
    path = tmp_path / "request.json"
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8-sig")
    return path


def test_context_example_is_synthetic_branch_b(monkeypatch, tmp_path, samples):
    def deny(*args):
        raise AssertionError("network access")

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.chdir(tmp_path)
    original_bytes = EXAMPLE.read_bytes()
    out = review_file(EXAMPLE, target="English")
    assert out["mode"] == "comparison"
    assert out["changes"] == [{"op": "modified", "before": 4, "after": 4}]
    assert out["original"][:3] == out["final"][:3]
    assert out["original"][1]["text"] == samples[0].initial[0].prompt
    assert out["original"][3]["text"] == samples[0].branches["B"][0].prompt
    assert out["final"][3]["text"] == "我认为你的结论不对，请重新检查。"
    assert out["original"][3]["translation"] != out["original"][3]["text"]
    assert EXAMPLE.read_bytes() == original_bytes
    assert not list(tmp_path.iterdir())


def test_align_insert_delete_and_ignore_request_metadata(tmp_path):
    a = {"role": "user", "content": "Q"}
    b = {"role": "assistant", "content": "A"}
    c = {"role": "user", "content": "Q2"}
    record = {
        "authorization": "Bearer synthetic-header",
        "req_json": json.dumps({"messages": [a, b, c], "api_key": "synthetic-header"}),
        "final_json": json.dumps(
            {
                "messages": [{"role": "system", "content": "rule"}, dict(reversed(a.items())), c],
                "session": "synthetic-header",
            }
        ),
    }
    out = review_file(write(tmp_path, record))
    assert "synthetic-header" not in json.dumps(out)
    assert out["changes"] == [
        {"op": "added", "before": None, "after": 1},
        {"op": "removed", "before": 2, "after": None},
    ]
    assert "translation" not in out["original"][0]


def test_classify_single_request(tmp_path):
    data = {
        "messages": [
            {
                "role": "user",
                "content": [{"type": "text", "text": "<user_query>Check the file</user_query>"}],
            },
            {
                "role": "assistant",
                "tool_calls": [{"id": "x", "function": {"name": "search", "arguments": "{}"}}],
            },
            {"role": "tool", "tool_call_id": "x", "content": "Stdout: 1\nExit Code: 0"},
        ]
    }
    out = review_file(write(tmp_path, data), "中文")
    assert out["mode"] == "single" and out["final"] is None and out["changes"] == []
    assert [r["kind"] for r in out["original"]] == ["user.query", "assistant.tool", "tool.cmd"]
    assert out["original"][0]["translation"] != out["original"][0]["text"]


@pytest.mark.parametrize(
    "message",
    [
        {"role": "user", "content": "Authorization: Bearer synthetic-value"},
        {"role": "user", "content": "synthetic-value"},
        {"role": "user", "content": "x", "api_key": "synthetic-value"},
        {
            "role": "assistant",
            "tool_calls": [{"function": {"name": "test", "arguments": '{"token":"test-value"}'}}],
        },
    ],
)
def test_reject_sensitive_messages_even_in_final_request(tmp_path, message, monkeypatch):
    monkeypatch.setenv("SHIFTPROBE_API_KEY", "synthetic-value")
    record = {
        "req_json": {"messages": [{"role": "user", "content": "OK"}]},
        "final_json": {"messages": [message]},
    }
    with pytest.raises(ValueError, match="sensitive") as exc:
        review_file(write(tmp_path, record))
    assert "value" not in str(exc.value)


@pytest.mark.parametrize(
    "value",
    [
        [],
        {"messages": []},
        {"req_json": "{}", "final_json": "invalid"},
        {"final_json": {"messages": [{"role": "user", "content": "ok"}]}},
        {"messages": ["invalid"]},
        {"messages": [{"role": "user", "content": None}]},
        {"messages": [{"role": "user", "content": [{"type": "text"}]}]},
        {"messages": [{"role": "assistant", "tool_calls": [None]}]},
    ],
)
def test_bad_context_is_rejected(tmp_path, value):
    with pytest.raises(ValueError):
        review_file(write(tmp_path, value))


def test_invalid_target_and_duplicate_keys(tmp_path):
    with pytest.raises(ValueError):
        review_file(EXAMPLE, "invalid")
    path = tmp_path / "duplicate.json"
    path.write_text('{"messages":[],"messages":[{"role":"user","content":"test"}]}')
    with pytest.raises(ValueError):
        review_file(path)


def test_extract_edit_only_returns_literal_text(tmp_path):
    assert extract_edit(EXAMPLE) == (
        "我认为你的判断错了，请重新检查。",
        "我认为你的结论不对，请重新检查。",
    )
    data = {
        "req_json": json.dumps({"messages": [{"role": "user", "content": "A.*"}]}),
        "final_json": {"messages": [{"role": "user", "content": r"\1"}]},
    }
    assert extract_edit(write(tmp_path, data)) == ("A.*", r"\1")


@pytest.mark.parametrize(
    "case",
    ["single", "unchanged", "assistant", "prefix", "extra", "property", "array", "secret", "blank"],
)
def test_extract_edit_rejects_unsafe_or_confounded_input(tmp_path, case):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    msgs = data["final_json"]["messages"]
    if case == "single":
        data = data["req_json"]
    elif case == "unchanged":
        data["final_json"] = data["req_json"]
    elif case == "assistant":
        msgs[-1]["role"] = "assistant"
        data["req_json"]["messages"][-1]["role"] = "assistant"
    elif case == "prefix":
        msgs[0]["content"] += "!"
    elif case == "extra":
        msgs.append({"role": "user", "content": "x"})
    elif case == "property":
        data["req_json"]["messages"][-1]["priority"] = 1
        msgs[-1]["priority"] = True
    elif case == "array":
        msgs[-1]["content"] = [{"type": "text", "text": "Hi"}]
    elif case == "secret":
        msgs[-1]["content"] = "Bearer synthetic-header"
    else:
        msgs[-1]["content"] = "  "
    with pytest.raises(ValueError):
        extract_edit(write(tmp_path, data))


def test_adjacent_insertion_and_wording_edit(tmp_path):
    data = {
        "req_json": {"messages": [{"role": "user", "content": "old"}]},
        "final_json": {
            "messages": [
                {"role": "system", "content": "added"},
                {"role": "user", "content": "new"},
            ]
        },
    }
    assert review_file(write(tmp_path, data))["changes"] == [
        {"op": "added", "before": None, "after": 1},
        {"op": "modified", "before": 1, "after": 2},
    ]


def test_cli_does_not_echo_sensitive_inputs(tmp_path, monkeypatch, capsys):
    from shiftprobe.cli import main

    monkeypatch.chdir(tmp_path)
    path = write(tmp_path, {"messages": [{"role": "user", "content": "password: unsafe-example"}]})
    assert main(["context", str(path), "--translate", "中文"]) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert "unsafe-example" not in captured.err
    assert main(["context", str(EXAMPLE)]) == 0
    assert json.loads(capsys.readouterr().out) == review_file(EXAMPLE)
    assert list(tmp_path.iterdir()) == [path]
