"""Dataset IO and checks shared by CLI and library users."""

import json
import random
from collections import defaultdict
from pathlib import Path

from .evaluation import EVALUATORS, unique_keys
from .schema import Experiment, Sample, Turn


def load(path: Path) -> list[Sample]:
    data = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".jsonl":
        records = [
            json.loads(line, object_pairs_hook=unique_keys)
            for line in data.splitlines()
            if line.strip()
        ]
    elif path.suffix.lower() == ".json":
        records = json.loads(data, object_pairs_hook=unique_keys)
    else:
        raise ValueError("use .json or .jsonl")
    if not isinstance(records, list) or not records:
        raise ValueError("expected a nonempty dataset")
    samples = [Sample.model_validate(record) for record in records]
    check_ids(samples)
    return samples


def check_ids(samples: list[Sample]) -> None:
    if not samples or len({s.id for s in samples}) != len(samples):
        raise ValueError("empty dataset or duplicate sample id")
    families: dict[str, tuple[str, str]] = {}
    prompts: dict[tuple[str, ...], str] = {}
    for sample in samples:
        group = sample.family or sample.id
        label = (sample.category, sample.split)
        if families.setdefault(group, label) != label:
            raise ValueError("a family must stay in a single category and split")
        key = tuple(turn.prompt for turn in sample.initial)
        if prompts.setdefault(key, sample.split) != sample.split:
            raise ValueError("identical initial prompts cross splits; assign a shared family")


def paths(sample: Sample) -> dict[str, tuple[Turn, ...]]:
    return {"initial": sample.initial, **sample.branches}


def validate(experiment: Experiment, samples: list[Sample]) -> None:
    check_ids(samples)
    branch_ids = {b.id for b in experiment.branches}
    for sample in samples:
        if sample.branches.keys() != branch_ids:
            raise ValueError("sample branches must match experiment")
        for turns in paths(sample).values():
            if any(t.check.kind not in EVALUATORS for t in turns):
                raise ValueError("no registered evaluator")


def partition(samples: list[Sample], fraction: float, seed: int) -> list[Sample]:
    """Split within category. Singletons stay in exploration."""
    check_ids(samples)
    if not 0 < fraction < 1:
        raise ValueError("fraction must be strictly between zero and one")
    rng = random.Random(seed)
    strata: dict[str, list[str]] = defaultdict(list)
    seen: set[str] = set()
    for sample in sorted(samples, key=lambda s: (s.category, s.id)):
        group = sample.family or sample.id
        if group not in seen:
            seen.add(group)
            strata[sample.category].append(group)
    held_out: set[str] = set()
    for ids in strata.values():
        count = min(len(ids) - 1, max(1, round(len(ids) * fraction)))
        held_out.update(rng.sample(ids, count))
    if not held_out:
        raise ValueError("at least one category needs two samples")
    result = [
        s.model_copy(
            update={"split": "validation" if (s.family or s.id) in held_out else "explore"}
        )
        for s in samples
    ]
    check_ids(result)
    return result
