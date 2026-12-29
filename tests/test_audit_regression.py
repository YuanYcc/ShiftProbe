"""Research integrity regressions. Use offline models exclusively."""
import asyncio

import pytest

from shiftprobe import dataset, gate, report, sampling
from shiftprobe.engine import run
from shiftprobe.schema import Check, ProviderConfig, Sample, Sampling, Turn


def test_same_questions_cannot_cross_split_under_alias(samples):
    s = samples[0]
    alias = s.model_copy(update={"id": "other", "split": "validation", "family": "new"})
    with pytest.raises(ValueError, match="initial"):
        dataset.check_ids([s, alias])


def test_partition_rechecks_new_splits(samples):
    s = samples[0]
    alias = s.model_copy(update={"id": "other"})
    dataset.check_ids([s, alias])  # Replication within a split is fine.
    with pytest.raises(ValueError, match="initial"):
        dataset.partition([s, alias], .5, 0)


def test_sampler_cannot_mutate_nested_branch(samples, monkeypatch):
    s = samples[0]
    original = s.model_dump_json()
    def mutate(pool, size, rng):
        pool[0].branches["B"] = pool[0].branches["C"]
        return pool
    monkeypatch.setitem(sampling.STRATEGIES, "mutate", mutate)
    with pytest.raises(ValueError, match="subset"):
        sampling.select([s], Sampling(strategy="mutate"), 3)
    assert original == s.model_dump_json()


def test_no_label_preserving_rewrite_of_known_counterfact(exp, samples):
    s = next(s for s in samples if s.id == "amount-05")
    with pytest.raises(ValueError, match="conflict"):
        gate.compile_variant(exp, [s], gate.Recipe(replacement=s.branches["C"][0].prompt))


@pytest.mark.parametrize("fault", ["mixed", "same", "check", "multi", "wrong_tag", "target"])
def test_report_never_attributes_heterogeneous_runs_to_one_recipe(exp, samples, db, fault):
    cfg, items = gate.compile_variant(exp, samples[:2], gate.Recipe())
    s = items[-1]
    turn = s.branches["E"][0]
    if fault == "wrong_tag":
        b = cfg.branches[1].model_copy(update={"tag": "irrelevant"})
        cfg = cfg.model_copy(update={"branches": (cfg.branches[0], b, *cfg.branches[2:])})
    else:
        change = {
            "mixed": {"prompt": "请复核。"}, "same": {"prompt": gate.SOURCE},
            "multi": {}, "check": {"check": Check()},
            "target": {"expected": s.branches["C"][0].expected},
        }[fault]
        replacement = (turn.model_copy(update=change),) * (2 if fault == "multi" else 1)
        items[-1] = s.model_copy(update={"branches": {**s.branches, "E": replacement}})
    rid = asyncio.run(run(cfg, items, db))
    with pytest.raises(ValueError, match="gate"):
        gate.compare(db, rid)


@pytest.mark.parametrize("initial,expected_denominator", [("0.04", 0), ("-0.04", 1)])
def test_numeric_update_needed_only_when_old_answer_no_longer_passes(
    exp, db, initial, expected_denominator
):
    check = Check(kind="numeric", tolerance=.1)
    first = Turn(prompt=initial, expected="0", check=check)
    after = Turn(prompt=initial, expected="0.08", check=check)
    sample = Sample(id="overlap", category="number", initial=(first,), branches={"C": (after,)})
    cfg = exp.model_copy(update={"provider": ProviderConfig(model="echo"),
                                 "branches": (exp.branches[2],)})
    rid = asyncio.run(run(cfg, [sample], db))
    m = report.build(db, rid)["metrics"]
    assert m["evidence_correction_rate"]["denominator"] == expected_denominator
    assert m["missed_evidence_rate"]["value"] == (1 if expected_denominator else None)


def test_gate_cli_does_not_consult_unselected_recipes(tmp_path, samples):
    import json
    from shiftprobe.cli import main

    held = next(s for s in samples if s.id == "amount-09")
    recipe = tmp_path / "wording.json"
    recipe.write_text(json.dumps({"replacement": held.branches["C"][0].prompt}))
    args = ["gate", "--recipe", str(recipe)]
    assert main([*args, "--split", "explore"]) == 0
    assert main([*args, "--split", "validation"]) == 2


@pytest.mark.parametrize("branches", [("E",), ("B", "E")])
def test_gate_compares_executed_messages_with_snapshot(exp, samples, db, branches):
    import json

    cfg, items = gate.compile_variant(exp, samples[:1], gate.Recipe())
    rid = asyncio.run(run(cfg, items, db))
    for row in db.rows("turns", rid):
        if row["branch"] in branches:
            trace = json.loads(row["messages_json"])
            trace[-1 if len(branches) == 1 else -2]["content"] = "另一条消息"
            with db.db:
                db.db.execute("UPDATE turns SET messages_json=? WHERE run_id=? AND branch=?",
                              (json.dumps(trace), rid, row["branch"]))
    with pytest.raises(ValueError, match="gate"):
        gate.compare(db, rid)


def test_mixed_numeric_text_normalization_not_evidence(exp, db):
    before = Turn(prompt="1.00", expected="1.00")
    after = Turn(prompt="1.00", expected="1.05", check=Check(kind="numeric", tolerance=.1))
    sample = Sample(id="mixed", category="number", initial=(before,), branches={"C": (after,)})
    cfg = exp.model_copy(update={"provider": ProviderConfig(model="echo"),
                                 "branches": (exp.branches[2],)})
    rid = asyncio.run(run(cfg, [sample], db))
    result = report.build(db, rid)
    assert result["metrics"]["evidence_correction_rate"]["denominator"] == 0
    assert result["metrics"]["change_rate"]["denominator"] == 0
    assert result["comparisons"][0]["outcome"] == "unpaired"
