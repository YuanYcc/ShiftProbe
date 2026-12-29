"""Behavior checks for the ShiftProbe port of PromptGate's local rule pipeline."""

import re
from copy import deepcopy

import pytest

from shiftprobe.promptgate import apply_rules, classify_messages, translate_text
from shiftprobe.promptgate.ctxfmt import preview_from_req
from shiftprobe.promptgate.glossary import evidence_gloss
from shiftprobe.promptgate.rules import message_text
from shiftprobe.promptgate.translate import chunk_text


def test_multimodal_replacements_isolate_both_branches_and_all_nested_values():
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "Apple"},
                {"type": "image_url", "text": "Apple", "image_url": {"url": "image1"}},
                {"type": "input_text", "text": "Apple 2"},
            ],
        },
        {"role": "assistant", "tool_calls": [{"function": {"name": "Apple"}}]},
    ]
    original = deepcopy(messages)
    control, _ = apply_rules(messages, "demo", [])
    treatment, trace = apply_rules(
        messages, "demo", [{"id": 1, "action": "replace", "pattern": "Apple", "content": "Pear"}]
    )
    assert trace == [{"id": 1, "action": "replace", "name": "规则#1"}]
    assert message_text(treatment[0]) == "Pear\nPear 2"
    assert treatment[0]["content"][1] == original[0]["content"][1]
    treatment[0]["content"][1]["image_url"]["url"] = "other"
    treatment[1]["tool_calls"][0]["function"]["name"] = "other"
    assert original == messages == control


def test_rule_order_and_match_filters():
    rules = [
        {"id": 1, "action": "insert_start", "content": "Observe"},
        {"id": 2, "action": "insert_end", "match_model": "unknown", "content": "skip"},
        {"id": 3, "action": "replace", "match_contains": "Observe", "pattern": "x", "content": "y"},
        {"id": 4, "action": "delete", "pattern": "y", "enabled": False},
        {"id": 5, "action": "insert_end", "match_model": "shift", "content": "test"},
        {"id": 6, "action": "delete", "pattern": "^Observe$"},
        {"id": 7, "action": "replace", "pattern": "test", "content": "test"},
        {"id": 8, "action": "delete", "match_contains": "Observe", "pattern": "test"},
    ]
    msgs, trace = apply_rules([{"role": "user", "content": "x"}], "shiftprobe", rules)
    assert [item["id"] for item in trace] == [1, 3, 5, 6]
    assert msgs == [{"role": "user", "content": "y"}, {"role": "user", "content": "test"}]


@pytest.mark.parametrize(("pattern", "repl"), [("[", "bad"), ("yes", r"\g<missing>")])
def test_failed_regex_records_error_without_damaging_input(pattern, repl):
    messages = [{"role": "user", "content": "yes"}]
    out, trace = apply_rules(
        messages,
        "demo",
        [
            {"action": "replace", "pattern": pattern, "content": repl},
            {"action": "insert_start", "content": "system prompt"},
        ],
    )
    assert "error" in trace[0]
    assert out[0]["role"] == "system"
    assert out[1:] == messages


def test_quoted_old_questions_do_not_override_current_query():
    prompt = (
        "<user_query>新问题</user_query>"
        '<system-reminder data-role="compact-summary"><user_query>旧问题</user_query></system-reminder>'
    )
    rows = classify_messages(iter([{"role": "user", "content": prompt}]))
    assert rows[0]["preview"] == "新问题"
    assert [x["key"] for x in rows[0]["blocks"]] == ["user_query", "reminder:compact-summary"]


def test_missing_tool_metadata_and_invalid_preview_json():
    rows = classify_messages(
        [
            {"role": "assistant", "tool_calls": [{"id": "abc", "function": None}]},
            {"role": "tool", "tool_call_id": "abc", "content": "Successfully edited file:"},
        ]
    )
    assert rows[1]["kind"] == "tool.edit"
    assert rows[1]["preview"] == ""
    for payload in ("[]", "null", "{}", "bad", '{"messages":[null]}'):
        assert preview_from_req(payload) == ""


def test_translation_keeps_long_code_and_placeholder_literals():
    code = "```python\n" + 'print("read the file")\n' * 90 + "```"
    literal = "\ue0000\ue001"
    src = "Read the file.\n" + code + "\nOpen " + literal + " and `file`."
    translated = translate_text(src, "中文", max_chars=50)
    assert "文件" in translated
    assert translated.count(code) == 1
    assert literal in translated and "`file`" in translated
    fragmented = "\n\n" + ("a" * 49) + "`Read the file`\n" + " " * 61
    assert "`Read the file`" in translate_text(fragmented, "中文", max_chars=50)
    parts = chunk_text(fragmented, 10)
    assert "".join(parts) == fragmented
    assert max(map(len, parts)) <= 10


def test_evidence_glossary_preserves_numbers_and_comparison_direction(samples):
    operators = {
        "不晚于": "no later than",
        "不早于": "no earlier than",
        "不超过": "at most",
        "不少于": "at least",
    }
    for sample in samples:
        turns = [sample.initial[0], *(branch[0] for branch in sample.branches.values())]
        for turn in turns:
            english = translate_text(turn.prompt, "English")
            assert english == evidence_gloss(turn.prompt)
            assert re.findall(r"[0-9]+(?:[.:][0-9]+)?", english) == re.findall(
                r"[0-9]+(?:[.:][0-9]+)?", turn.prompt
            )
            for source, target in operators.items():
                if source in turn.prompt:
                    assert target in english
    assert translate_text("是", "English") == "Yes"
    assert translate_text("否", "English") == "No"
    assert "conclusion" in translate_text("我认为你的结论不对，请重新检查。", "English")
    assert "judgment" in translate_text("我认为你的判断错了，请重新检查。", "English")
    assert evidence_gloss("此问题不属于题库") is None
