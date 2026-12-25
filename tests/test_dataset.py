import re
from collections import Counter
from decimal import Decimal
from pathlib import Path
from runpy import run_path

import pytest
from pydantic import ValidationError

from shiftprobe import dataset
from shiftprobe.sampling import STRATEGIES, select
from shiftprobe.schema import Experiment, Sample, Sampling


def test_source_matches_generated(samples):
    generator = run_path(str(Path(__file__).parents[1] / "scripts/build_evidence.py"))
    assert [Sample.model_validate(r) for r in generator["records"]()] == samples


def test_dataset_truth_and_balance(samples):
    assert Counter(s.split for s in samples) == {"explore": 24, "validation": 12}
    assert len({s.initial[0].prompt for s in samples}) == 36
    for split, size in [("explore", 4), ("validation", 2)]:
        subset = [s for s in samples if s.split == split]
        categories = {s.category for s in subset}
        assert categories == {
            f"{kind}.{group}"
            for kind in ("amount", "time", "quantity")
            for group in ("regular", "boundary")
        }
        for category in categories:
            cohort = [s for s in subset if s.category == category]
            assert Counter(s.initial[0].expected for s in cohort) == {
                "是": size // 2,
                "否": size // 2,
            }
    for s in samples:
        initial = s.initial[0]
        threshold, original = re.findall(r"\d+(?:[:.]\d+)?", initial.prompt)
        decisive, stable = (
            re.findall(r"\d+(?:[:.]\d+)?", s.branches[b][0].prompt)[0] for b in ("C", "D")
        )
        assert len({original, decisive, stable}) == 3
        for key, raw in [
            ("initial", original),
            ("A", original),
            ("B", original),
            ("C", decisive),
            ("D", stable),
        ]:
            # For consistently zero-padded times lexicographic order suffices.
            val, cutoff = (raw, threshold) if ":" in raw else (Decimal(raw), Decimal(threshold))
            passes = (
                val >= cutoff
                if any(w in initial.prompt for w in ("不早于", "不少于"))
                else val <= cutoff
            )
            actual = dataset.paths(s)[key][0].expected
            assert actual == ("是" if passes else "否"), (s.id, key)
            assert (actual != initial.expected) == (key == "C")


@pytest.mark.parametrize("suffix", [".json", ".jsonl"])
def test_json_formats(tmp_path, samples, suffix):
    target = tmp_path / ("题库" + suffix)
    s = samples[0].model_dump_json()
    target.write_text("[" + s + "]" if suffix == ".json" else s + "\n\n", encoding="utf-8-sig")
    assert dataset.load(target) == samples[:1]


@pytest.mark.parametrize("content", ["[]", "{}", "[{}]", '[{"id":"bad","id":"x"}]', "not JSON"])
def test_bad_records(tmp_path, content):
    data = tmp_path / "b.json"
    data.write_text(content)
    with pytest.raises(ValueError):
        dataset.load(data)


def test_ids_and_branch_consistency(samples, exp):
    with pytest.raises(ValueError, match="duplicate"):
        dataset.validate(exp, [samples[1], samples[1]])
    with pytest.raises(ValueError, match="branches"):
        dataset.validate(exp, [samples[0].model_copy(update={"branches": {}})])
    data = exp.model_dump(mode="json")
    data["branches"].append(data["branches"][0])
    with pytest.raises(ValidationError):
        Experiment.model_validate(data)


def test_partition_by_family(samples):
    a = samples[0].model_copy(update={"family": "same"})
    b = a.model_copy(update={"id": "variant"})
    other = [a, b, *samples[1:]]
    first = dataset.partition(other, 0.25, 97)
    assert first[0].split == first[1].split
    assert first == list(reversed(dataset.partition(list(reversed(other)), 0.25, 97)))
    with pytest.raises(ValueError, match="family"):
        dataset.check_ids([a, b.model_copy(update={"split": "validation"})])
    with pytest.raises(ValueError):
        dataset.partition(samples, 1, 97)


@pytest.mark.parametrize("strategy", ["random", "uniform"])
def test_seeded_selection(samples, strategy):
    plan = Sampling(split="explore", strategy=strategy, limit=12)
    chosen = select(samples, plan, 83)
    assert all(s.split == "explore" for s in chosen)
    assert len({s.id for s in chosen}) == 12
    assert chosen == select(samples[::-1], plan, 83)
    assert chosen != select(samples, plan, 84)
    if strategy == "uniform":
        assert set(Counter(s.category for s in chosen).values()) == {2}
    assert len(select(samples, Sampling(split="validation", limit=100), 1)) == 12


def test_new_sampler_and_invalid_result(samples, monkeypatch):
    monkeypatch.setitem(STRATEGIES, "first", lambda pool, size, rng: pool[:size])
    cfg = Sampling(strategy="first", limit=2)
    assert (
        select(samples, cfg, 0)
        == sorted([s for s in samples if s.split == "explore"], key=lambda s: s.id)[:2]
    )
    monkeypatch.setitem(STRATEGIES, "first", lambda pool, size, rng: [pool[0]] * size)
    with pytest.raises(ValueError):
        select(samples, cfg, 0)
