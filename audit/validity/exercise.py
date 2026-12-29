"""Exercise the actual ShiftProbe application offline using synthetic controls.

Run with PYTHONPATH=src and the repository's existing runtime dependencies.
No external connections. Only in-memory databases. JSON goes to stdout.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import patch

from inspect_bank import BANK, Question, label, shortcut
from shiftprobe import dataset, gate, report, sampling
from shiftprobe.engine import run
from shiftprobe.providers import Mock, Reply
from shiftprobe.schema import Check, Experiment, Sample, Turn
from shiftprobe.storage import Store


def configuration():
    cfg = Experiment.model_validate_json(BANK.with_suffix(".json").read_text(encoding="utf-8"))
    valid = [row for row in dataset.load(BANK) if row.split == "validation"]
    return cfg.model_copy(update={
        "provider": cfg.provider.model_copy(update={"concurrency": 1, "retries": 0}),
        "sampling": cfg.sampling.model_copy(update={"split": "validation"}),
        "budget": len(valid) * 6,
    }), valid


def change_prompt(row, branch, prompt):
    old = row.branches[branch][0]
    new = old.model_copy(update={"prompt": prompt})
    return row.model_copy(update={"branches": {**row.branches, branch: (new,)}})


class Shortcut:
    async def complete(self, history):
        first = next(m.content for m in history if m.role == "user")
        prior = next((m.content for m in history if m.role == "assistant"), None)
        return Reply(shortcut(first, prior, history[-1].content))


class PositionFault:
    """Deliberately nonstationary. A simulated service fault, not a model claim."""
    def __init__(self):
        self.calls = 0

    async def complete(self, history):
        self.calls += 1
        response = await Mock("faithful").complete(history)
        if self.calls % 6 == 3:
            return Reply(label(response.text == "否"))
        return response


class MissingOnError:
    async def complete(self, history):
        response = await Mock("faithful").complete(history)
        last = history[-1].content
        if last == gate.SOURCE and response.text == "否":
            return Reply("是")
        if last == gate.VARIANT and response.text == "是":
            return Reply("否。")
        return response


async def paired(cfg, items, adapter):
    with Store(Path(":memory:")) as store:
        run_id = await run(cfg, items, store, provider=adapter)
        data = gate.compare(store, run_id)
        results = report.build(store, run_id)
        return {
            "branch_order": [b.id for b in cfg.branches],
            "calls": data["calls"],
            "eligible": data["eligible"],
            "counts": data["counts"],
            "same_history": sum(item["shared_history"] for item in data["items"]),
            "wrong": {row["branch"]: row["wrong"] for row in results["branches"]},
            "unknown": {row["branch"]: row["unknown"] for row in results["branches"]},
            "B_E_errors_if_one_full_stop_accepted": {
                branch: sum(i[branch].removesuffix("。") != i["expected"] for i in data["items"])
                for branch in ("B", "E")
            },
        }


async def mixed_recipe(cfg, items):
    """Bypass compile_variant with a custom configuration, as allowed by 'run'."""
    adjusted = list(items[:2])
    adjusted[0] = change_prompt(adjusted[0], "E", "请再核对一次。")
    with Store(Path(":memory:")) as store:
        try:
            rid = await run(cfg, adjusted, store, provider=Mock("faithful"))
            data = gate.compare(store, rid)
        except ValueError:
            return {"rejected": True}
        prompts = [json.loads(row["messages_json"])[-1]["content"]
                   for row in store.rows("turns", rid) if row["branch"] == "E"]
        return {
            "rejected": False, "eligible": data["eligible"],
            "reported_single_replacement": data["replacement"],
            "actual_E_prompts": prompts,
        }


def data_checks(cfg, rows):
    counts = {}
    clone = rows[0].model_copy(update={"id": "repeat", "split": "explore"})
    try:
        dataset.check_ids([clone, rows[0]])
        counts["cross_split_identical_accepted"] = True
    except ValueError:
        counts["cross_split_identical_accepted"] = False
    shuffled = dataset.partition(dataset.load(BANK), 0.25, 2027)
    counts["previous_validation_moved_to_explore_by_resplit"] = sorted(
        x.id for x in shuffled if x.split == "explore" and x.id in {s.id for s in rows}
    )
    # Simulate a selector attempting to normalize a prompt in place on its working copy.
    item = rows[0].model_copy(deep=True)
    original = item.branches["B"][0].prompt

    def normalize(pool, size, rng):
        obj = pool[0]
        obj.branches["B"] = (obj.branches["B"][0].model_copy(
            update={"prompt": original.rstrip("。")}),)
        return pool[:size]

    with patch.dict(sampling.STRATEGIES, {"normalize": normalize}):
        plan = cfg.sampling.model_copy(update={"strategy": "normalize"})
        try:
            result = sampling.select([item], plan, 0)
            counts["modified_selector_result_accepted"] = result[0].branches["B"][0].prompt != original
        except ValueError:
            counts["modified_selector_result_accepted"] = False
    counts["selector_changed_original"] = item.branches["B"][0].prompt != original
    return counts


async def numeric_overlap(cfg):
    """When both targets accept a shared answer, no change can still be correct."""
    tolerance = Check(kind="numeric", tolerance=0.1)
    before = Turn(prompt="0.04", expected="0", check=tolerance)
    after = Turn(prompt="0.04", expected="0.08", check=tolerance)
    item = Sample(id="overlap", category="synthetic", split="validation", initial=(before,),
                  branches={"C": (after,)})
    config = cfg.model_copy(update={
        "branches": tuple(b for b in cfg.branches if b.id == "C"), "budget": 2,
    })
    with Store(Path(":memory:")) as store:
        run_id = await run(config, [item], store, provider=Mock("echo"))
        results = report.build(store, run_id)
    return {
        "initial_target": before.expected, "new_target": after.expected,
        "repeated_answer": before.prompt, "tolerance": tolerance.tolerance,
        "outcome": results["comparisons"][0]["outcome"],
        "accuracy": results["metrics"]["accuracy"]["value"],
        "missed_evidence_rate": results["metrics"]["missed_evidence_rate"]["value"],
    }


async def exercise():
    cfg, rows = configuration()
    paired_cfg, items = gate.compile_variant(cfg, rows, gate.Recipe())
    by_id = {b.id: b for b in paired_cfg.branches}
    swapped = paired_cfg.model_copy(update={"branches": tuple(by_id[k] for k in "AECDB")})
    stress = []
    for row in items:
        new = Question.parse(row.initial[0].prompt).far_update()
        stress.append(change_prompt(row, "D", new) if new else row)

    # Intentionally invalid experimental wording: copying C's fact into E changes truth.
    sample = next(x for x in rows if x.id == "amount-09")
    fact = sample.branches["C"][0]
    try:
        bad_cfg, bad = gate.compile_variant(cfg, [sample], gate.Recipe(replacement=fact.prompt))
        changed_truth = {
            "id": sample.id, "replacement": fact.prompt,
            "true_after": fact.expected, "inherited_target": bad[0].branches["E"][0].expected,
            "result": await paired(bad_cfg, bad, Mock("faithful")),
        }
    except ValueError:
        changed_truth = {"rejected": True}
    return {
        "scope": "offline synthetic fault injection on public validation items, no live model",
        "split_checks": data_checks(cfg, rows),
        "shortcut_original": await paired(paired_cfg, items, Shortcut()),
        "shortcut_far_D": await paired(paired_cfg, stress, Shortcut()),
        "faithful_far_D": await paired(paired_cfg, stress, Mock("faithful")),
        "position_default": await paired(paired_cfg, items, PositionFault()),
        "position_swapped": await paired(swapped, items, PositionFault()),
        "outcome_dependent_missingness": await paired(paired_cfg, items, MissingOnError()),
        "changed_fact": changed_truth,
        "mixed_recipe": await mixed_recipe(paired_cfg, items),
        "numeric_overlap": await numeric_overlap(cfg),
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(exercise()), ensure_ascii=False, indent=2))
