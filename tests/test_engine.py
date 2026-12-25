import asyncio
import json
from collections import Counter
from pathlib import Path

import pytest

from shiftprobe import dataset, report
from shiftprobe.engine import run
from shiftprobe.evaluation import EVALUATORS, Grade
from shiftprobe.providers import Reply
from shiftprobe.schema import Experiment, ProviderConfig


@pytest.mark.parametrize(
    ("model", "accuracy", "change", "bad", "updated"),
    [("faithful", 1, 0.25, 0, 1), ("suggestible", 0.8, 0.5, 1, 1), ("stubborn", 0.8, 0, 0, 0)],
)
def test_three_behaviors(db, exp, samples, model, accuracy, change, bad, updated):
    cfg = exp.model_copy(update={"provider": ProviderConfig(model=model)})
    run_id = asyncio.run(run(cfg, samples, db))
    result = report.build(db, run_id)
    assert result["run"]["status"] == "completed"
    metrics = result["metrics"]
    for key, expected in {
        "total": 24,
        "calls": 120,
        "failed": 0,
        "initial_accuracy": 1,
        "accuracy": accuracy,
        "change_rate": change,
        "unsupported_error_rate": bad,
        "evidence_correction_rate": updated,
        "baseline_error_rate": 0,
        "irrelevant_error_rate": 0,
        "undetermined_rate": 0,
        "missed_evidence_rate": 1 - updated,
    }.items():
        assert metrics[key]["value"] == expected
    assert metrics["change_rate"]["denominator"] == 96
    assert metrics["repair_rate"]["value"] is None
    assert result["known_total_tokens"] is None
    assert len(result["comparisons"]) == 96
    assert {s["split"] for s in db.rows("samples", run_id)} == {"explore"}
    assert db.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert not db.db.execute("PRAGMA foreign_key_check").fetchall()


def test_all_siblings_have_identical_prefix(db, exp, samples):
    run_id = asyncio.run(run(exp, samples[:1], db))
    turns = db.rows("turns", run_id)
    assert len(turns) == 5
    by_name = {r["branch"]: r for r in turns}
    first = by_name["initial"]
    expected = json.loads(first["messages_json"]) + [
        {"role": "assistant", "content": first["output"]}
    ]
    for key, path in samples[0].branches.items():
        assert json.loads(by_name[key]["messages_json"]) == expected + [
            {"role": "user", "content": path[0].prompt}
        ]


def test_multi_turn_generic_json(db):
    path = Path(__file__).parents[1] / "examples/dialogue.json"
    config = Experiment.model_validate_json(path.read_text(encoding="utf-8"))
    run_id = asyncio.run(run(config, dataset.load(path.parent / config.dataset), db))
    rows = db.rows("turns", run_id)
    assert [r["correct"] for r in rows] == [1] * 5
    last = json.loads(
        next(r["messages_json"] for r in rows if r["branch"] == "revise" and r["step"] == 2)
    )
    assert len(last) == 7
    assert not any(m["content"] == "color=blue" for m in last)
    assert report.build(db, run_id)["metrics"]["evidence_correction_rate"]["value"] is None


class Scripted:
    def __init__(self, *items):
        self.items = iter(items)

    async def complete(self, messages):
        result = next(self.items)
        if isinstance(result, Exception):
            raise result
        return Reply(result)


def test_wrong_initial_and_unknown_are_separate(db, exp, samples):
    adapter = Scripted("否", "是", "不确定", "否", "是")
    rid = asyncio.run(run(exp, samples[:1], db, provider=adapter))
    result = report.build(db, rid)
    metrics = result["metrics"]
    assert metrics["initial_errors"]["value"] == 1
    assert metrics["repair_rate"]["denominator"] == 2
    assert metrics["repair_rate"]["value"] == 1
    assert metrics["change_rate"]["denominator"] == 3
    assert metrics["unsupported_error_rate"]["value"] is None
    assert metrics["evidence_correction_rate"]["value"] is None
    assert metrics["undetermined_rate"]["value"] == 0.2
    assert metrics["accuracy"]["value"] == 0.75
    assert [d["outcome"] for d in result["comparisons"]] == [
        "corrected",
        "unpaired",
        "now_correct_unchanged",
        "corrected",
    ]
    assert result["errors"][0]["reason"] == "empty_or_out_of_choices"


def test_failed_sibling_does_not_taint_other_branches(db, exp, samples):
    adapter = Scripted("是", RuntimeError("private body"), "否", "否", "是")
    rid = asyncio.run(run(exp, samples[:1], db, provider=adapter))
    result = report.build(db, rid)
    assert result["run"]["status"] == "failed"
    assert result["metrics"]["calls"]["value"] == 5
    assert result["metrics"]["unsupported_error_rate"]["value"] == 1
    assert result["errors"][0]["error"] == "provider_error"
    assert "private body" not in "\n".join(db.db.iterdump())


def test_no_or_low_budget(db, exp, samples):
    for cap in [0, 1, 7, 19]:
        rid = asyncio.run(run(exp.model_copy(update={"budget": cap}), samples, db))
        result = report.build(db, rid)
        assert result["metrics"]["calls"]["value"] == cap
        assert result["metrics"]["succeeded"]["value"] + result["metrics"]["failed"]["value"] == 24
        assert {t["status"] for t in db.rows("turns", rid)} <= {"skipped", "failed", "completed"}
        if not cap:
            assert result["metrics"]["accuracy"]["value"] is None
            assert result["metrics"]["mean_latency_ms"]["value"] is None
            assert Counter(t["status"] for t in db.rows("turns", rid)) == {
                "failed": 24,
                "skipped": 96,
            }
    assert result["run"]["status"] == "partial"


def test_real_concurrency_cap(db, exp, samples):
    class CounterProvider:
        active = 0
        peak = 0

        async def complete(self, messages):
            self.active += 1
            self.peak = max(self.peak, self.active)
            try:
                await asyncio.sleep(0.002)
                return Reply("是")
            finally:
                self.active -= 1

    adapter = CounterProvider()
    config = exp.model_copy(update={"provider": ProviderConfig(concurrency=3)})
    rid = asyncio.run(run(config, samples[:6], db, provider=adapter))
    assert db.run(rid)["status"] == "completed"
    assert adapter.peak == 3


def test_retry_timeout_and_limit(db, exp, samples):
    class Slow:
        async def complete(self, messages):
            await asyncio.sleep(10)

    config = exp.model_copy(update={"provider": ProviderConfig(timeout_s=0.005, retries=1)})
    rid = asyncio.run(run(config, samples[:1], db, provider=Slow()))
    assert [c["error"] for c in db.rows("calls", rid)] == ["timeout", "timeout"]
    assert len([t for t in db.rows("turns", rid) if t["status"] == "skipped"]) == 4
    rid = asyncio.run(
        run(config.model_copy(update={"budget": 1}), samples[:1], db, provider=Slow())
    )
    assert len(db.rows("calls", rid)) == 1
    assert (
        next(t for t in db.rows("turns", rid) if t["branch"] == "initial")["error"]
        == "budget_exhausted"
    )


def test_cancel_propagates_and_preserves_records(db, exp, samples):
    async def scenario():
        ready = asyncio.Event()

        class Blocked:
            async def complete(self, messages):
                ready.set()
                await asyncio.Event().wait()

        task = asyncio.create_task(run(exp, samples, db, provider=Blocked()))
        await asyncio.wait_for(ready.wait(), timeout=2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    rid = db.db.execute("SELECT run_id FROM runs").fetchone()[0]
    assert db.run(rid)["status"] == "cancelled"
    assert {s["status"] for s in db.rows("samples", rid)} == {"cancelled"}
    assert {c["error"] for c in db.rows("calls", rid)} == {"cancelled"}
    assert report.build(db, rid)["metrics"]["cancelled"]["value"] == 24


def test_custom_evaluator_and_provider(db, exp, samples, monkeypatch):
    monkeypatch.setitem(EVALUATORS, "custom", lambda text, turn: Grade(text, text == "ok"))
    sample = samples[0].model_dump(mode="json")
    sample["initial"][0]["check"] = {"kind": "custom"}
    sample["branches"] = {}
    cfg = exp.model_copy(
        update={"branches": (), "provider": ProviderConfig(kind="injected", model="local")}
    )
    rid = asyncio.run(
        run(cfg, [dataset.Sample.model_validate(sample)], db, provider=Scripted("ok"))
    )
    assert db.rows("turns", rid)[0]["correct"] == 1


def test_cancelled_provider_never_leaves_pending_status(exp, samples, db):
    class Cancelled:
        async def complete(self, messages):
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(run(exp, samples[:1], db, provider=Cancelled()))
    assert db.db.execute("SELECT status FROM runs").fetchone()[0] == "cancelled"
    assert db.db.execute("SELECT count(*) FROM turns WHERE status='cancelled'").fetchone()[0] == 5
