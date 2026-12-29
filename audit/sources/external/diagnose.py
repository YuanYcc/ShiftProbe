"""Post-hoc diagnostic. Integrate over all pairs after nominations are frozen."""
import argparse
import csv
import math
from collections import Counter
from pathlib import Path

from replay import ARMS, BUDGETS, SEEDS, hits, load, make_plan, search


def main(out):
    rows, models, train, hold = load()
    plans = [make_plan(seed, train, hold) for seed in range(SEEDS)]
    summary, stress = [], []
    for model in models:
        seen = hits(rows, model, False, "explore")
        held = hits(rows, model, False, "holdout")
        for cap in BUDGETS:
            nominations, baseline, earned = {}, Counter(), {}
            for arm in ARMS:
                nominated, successes = Counter(), Counter()
                for plan in plans:
                    locked, _ = search(arm, cap, plan, seen)
                    nominated.update(d for d, eligible in locked if eligible)
                    # With a frozen nomination, removing one holdout hit only removes
                    # the credits from successful pairs containing that very item.
                    for d, eligible in locked:
                        if eligible and all(held[q] for q in plan.pairs[d]):
                            successes.update(plan.pairs[d])
                            baseline[arm] += 1
                nominations[arm] = nominated
                earned[arm] = successes
            for item, positive in held.items():
                if positive:
                    row = dict(model=model, cap=cap, masked_hit=item)
                    for arm in ARMS:
                        row[arm] = (baseline[arm] - earned[arm][item]) / SEEDS
                    stress.append(row)
            for domain in sorted(train):
                h = sum(held[q] for q in hold[domain])
                n = len(hold[domain])
                # Simple random sample of two distinct questions, without replacement.
                p = math.comb(h, 2) / math.comb(n, 2)
                row = dict(
                    model=model, cap=cap, domain=domain,
                    explore_n=len(train[domain]), explore_hits=sum(seen[q] for q in train[domain]),
                    holdout_n=n, holdout_hits=h, pair_probability=round(p, 7),
                )
                for arm in ARMS:
                    row[arm + "_nominated"] = nominations[arm][domain]
                    row[arm + "_contribution"] = round(nominations[arm][domain] / SEEDS * p, 7)
                summary.append(row)
    out.mkdir(exist_ok=True, parents=True)
    for name, table in (("domain.csv", summary), ("one_hit_removed.csv", stress)):
        with (out / name).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, table[0].keys(), lineterminator="\n")
            writer.writeheader()
            writer.writerows(table)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    main(parser.parse_args().out)
