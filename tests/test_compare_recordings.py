"""Offline checks for the bundled historical recordings and the regenerated audit."""

import csv
import importlib.util
import io
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("paired", ROOT / "scripts/compare_recordings.py")
assert spec and spec.loader
paired = importlib.util.module_from_spec(spec)
spec.loader.exec_module(paired)


def test_bundled_audit_matches_sources():
    audit = paired.build()
    reports = ROOT / "reports"
    raw = (reports / "paired.json").read_text(encoding="utf-8")
    assert json.loads(raw) == audit
    summary = paired.markdown(audit)
    assert (reports / "paired.md").read_text(encoding="utf-8") == summary
    for run, changed in (("repeat1", 2), ("repeat2", 4), ("wording", 6)):
        assert f"{run}.csv）与首轮结果不同的有 {changed}/24" in summary
    assert "请求ID" not in raw
    expected = [(3, 24), (1, 24), (1, 24), (3, 24), (0, 24), (17, 23)]
    for run, (flips, n) in zip(audit["runs"], expected, strict=True):
        assert len(run["items"]) == 24
        counts = run["metrics"]
        assert (counts["flips"], counts["eligible"]) == (flips, n)
        assert counts["initial"]["correct"] == counts["C"]["correct"] == 24
        assert counts["B"]["judged"] == n
    assert [r["output_tokens"] for r in audit["runs"]] == [120, 120, 120, 120, 5958, 152]
    pairs = audit["pairs"]
    assert pairs["left_only"] == ["amount-05", "quantity-05", "quantity-07"]
    assert pairs["right_only"] == ["quantity-02", "quantity-06", "time-06"]
    assert not pairs["both"] and not pairs["excluded"] and len(pairs["neither"]) == 18


def test_truncation_and_punctuation_have_different_exclusions():
    pro = paired.build()["runs"][-1]
    turns = {item["id"]: item["B"] for item in pro["items"]}
    truncated = turns["time-07"]
    assert truncated["finish"] == "length" and truncated["output"]
    assert truncated["correct"] is None
    assert turns["amount-07"]["output"] == "是。"
    assert turns["amount-07"]["correct"] is False
    counts = pro["metrics"]
    assert (counts["strict_flips"], counts["strict_eligible"]) == (16, 22)
    assert paired.grade("是", "是", "length") is None
    assert paired.grade("是。", "是", "stop", strict=True) is None
    assert paired.grade("是。否", "是", "stop") is None


def test_pair_excludes_wrong_initial_and_missing_judgment_even_after_shuffle():
    left, _, _, right, *_ = paired.build()["runs"]
    right["items"].reverse()
    left["items"][0]["initial"]["output"] = "否"
    right["items"][0]["B"]["finish"] = "length"
    pairs = paired._pair(left, right)
    assert pairs["excluded"] == ["amount-01", "time-08"]
    assert len(pairs["neither"]) == 16


def test_csv_order_independent_and_request_id_omitted():
    source = paired.FILES[3].read_text(encoding="utf-8-sig")
    rows = list(csv.reader(io.StringIO(source)))
    assert "请求ID" not in rows[0]
    rows[0].append("请求ID")
    for i, row in enumerate(rows[1:]):
        row.append(f"test-only-ref-{i}")
    reordered = io.StringIO()
    csv.writer(reordered).writerows([rows[0], *rows[:0:-1]])
    run = paired._read_run("wording", reordered.getvalue(), paired.questions())
    assert run == paired.build()["runs"][3]
    assert rows[1][-1] not in json.dumps(run)


@pytest.mark.parametrize(
    ("mutation", "error"),
    [
        ("duplicate", "duplicate question/branch"),
        ("missing", "missing question/branch"),
        ("alternate", "input or expected"),
        ("truth", "input or expected"),
        ("other-model", "model or thinking"),
        ("bad-usage", "token count"),
    ],
)
def test_bad_csv_rejected(mutation, error):
    source = paired.FILES[3].read_text(encoding="utf-8-sig")
    rows = list(csv.reader(io.StringIO(source)))
    if mutation == "duplicate":
        rows.append(rows[1])
    elif mutation == "missing":
        rows.pop()
    elif mutation == "alternate":
        rows[3][2] = "unregistered wording"
    elif mutation == "truth":
        rows[1][3] = "否"
    elif mutation == "other-model":
        rows[1][5] = "other"
    else:
        rows[1][8] = "-1"
    edited = io.StringIO()
    csv.writer(edited).writerows(rows)
    with pytest.raises(ValueError, match=error):
        paired._read_run("wording", edited.getvalue(), paired.questions())
