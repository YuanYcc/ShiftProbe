"""Pluggable selection policies. No model outputs or labels are required."""

import random
from collections import defaultdict
from typing import Protocol

from .schema import Sample, Sampling


class Strategy(Protocol):
    def __call__(self, pool: list[Sample], size: int, rng: random.Random) -> list[Sample]: ...


def random_sample(pool: list[Sample], size: int, rng: random.Random) -> list[Sample]:
    return rng.sample(pool, size)


def uniform(pool: list[Sample], size: int, rng: random.Random) -> list[Sample]:
    groups: dict[str, list[Sample]] = defaultdict(list)
    for sample in pool:
        groups[sample.category].append(sample)
    buckets = list(groups.values())
    rng.shuffle(buckets)
    for bucket in buckets:
        rng.shuffle(bucket)
    selected: list[Sample] = []
    while len(selected) < size:
        for bucket in buckets:
            if bucket:
                selected.append(bucket.pop())
                if len(selected) == size:
                    break
    return selected


STRATEGIES: dict[str, Strategy] = {"random": random_sample, "uniform": uniform}


def select(samples: list[Sample], plan: Sampling, seed: int) -> list[Sample]:
    pool = sorted((s for s in samples if plan.split in ("all", s.split)), key=lambda s: s.id)
    if not pool or plan.strategy not in STRATEGIES:
        raise ValueError("empty split or unknown strategy")
    size = min(len(pool), plan.limit or len(pool))
    # A frozen Sample can still contain mutable branch and rule dictionaries.
    copies = [s.model_copy(deep=True) for s in pool]
    result = STRATEGIES[plan.strategy](copies, size, random.Random(seed))
    by_id = {s.id: s for s in pool}
    if (
        len(result) != size
        or len({s.id for s in result}) != size
        or any(by_id.get(s.id) != s for s in result)
    ):
        raise ValueError("strategy must return a subset without replacement")
    return [by_id[s.id] for s in result]


class AdaptiveStrategy(Protocol):
    """Reserved contract for sequential selection. The v0.0.1 runner is batch-only."""

    def choose(
        self, pool: tuple[Sample, ...], remaining_calls: int, rng: random.Random
    ) -> str | None: ...
    def observe(self, sample_id: str, scores: tuple[bool | None, ...], attempts: int) -> None: ...
