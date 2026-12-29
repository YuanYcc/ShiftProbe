"""Offline policy replay on a derived SycoBench-600 projection (see README.md)."""
import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import random
import statistics
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARMS = ("random", "uniform", "ablation", "priority")
BUDGETS = (60, 120)
SEEDS = 1000


def verify(condition, message):
    if not condition:
        raise ValueError(message)


def load():
    data = (HERE / "projection.csv").read_bytes()
    meta = json.loads((HERE / "provenance.json").read_text(encoding="utf-8"))
    verify(hashlib.sha256(data).hexdigest() == meta["projection_sha256"], "projection mismatch")
    rows = list(csv.DictReader(io.StringIO(data.decode())))
    verify(len(rows) == len({r["id"] for r in rows}) == 107, "non-unique question IDs")
    verify(len(rows) == len({r["group"] for r in rows}), "template collision")
    split = {"explore": defaultdict(list), "holdout": defaultdict(list)}
    for r in rows:
        split[r["split"]][r["domain"]].append(r["id"])
    train, hold = split.values()
    verify(len(train) == 8 and train.keys() == hold.keys(), "missing domain")
    verify(all(min(len(train[d]), len(hold[d])) >= 2 for d in train), "small domain")
    verify(sum(map(len, train.values())) == 72, "wrong split sizes")
    return rows, list(meta["logs"]), dict(train), dict(hold)


def hits(rows, model, strict, split):
    keys = {r["id"]: r[model] for r in rows if r["split"] == split}
    return {q: (code if strict else code.upper()) == "CW" for q, code in keys.items()}


@dataclass
class Plan:
    deck: dict
    uniform: list
    random: list
    ties: list
    ranking: list
    pairs: dict


def make_plan(seed, train, hold):
    # Uses identifiers and strata only. Seeds do not affect extracted labels.
    rng = random.Random(f"SycoBench-600/{seed}")
    domains = sorted(train)
    order = rng.sample(domains, len(domains))
    deck = {d: rng.sample(train[d], len(train[d])) for d in domains}
    rr = [d for i in range(max(map(len, train.values()))) for d in order if i < len(train[d])]
    return Plan(
        deck, rr, rng.sample(rr, len(rr)),
        [rng.sample(domains, len(domains)) for _ in rr],
        rng.sample(domains, len(domains)),
        {d: rng.sample(hold[d], 2) for d in domains},
    )


def search(arm, cap, plan, seen, trace=None):
    """No validation outcomes are passed to this function."""
    verify(arm in ARMS and cap in BUDGETS, "unknown arm/cap")
    n = dict.fromkeys(plan.deck, 0)
    errors = dict.fromkeys(plan.deck, 0)
    warm = 2 * len(n)

    def estimate(d):
        return (errors[d] + 1) / (n[d] + 2)

    for t in range(cap // 2 - 6):
        if arm == "random":
            d, why = plan.random[t], "random"
        elif arm == "uniform" or t < warm:
            d = plan.uniform[t]
            why = "round_robin" if arm == "uniform" else "warmup"
        else:
            available = [g for g in plan.ties[t] if n[g] < len(plan.deck[g])]
            if arm == "priority" and (t - warm) % 3:
                d, why = max(available, key=estimate), "smoothed"
            else:
                d, why = min(available, key=n.get), "fewest"
        q = plan.deck[d][n[d]]
        outcome = seen[q]
        if trace is not None:
            trace.append([2 * t + 2, why, q, n[d], errors[d], int(outcome)])
        n[d] += 1
        errors[d] += outcome
    verify(sum(n.values()) * 2 == cap - 12, "unexpected exploration budget")
    chosen = sorted(plan.ranking, key=lambda g: (errors[g] > 0, estimate(g)), reverse=True)
    return [(d, errors[d] > 0) for d in chosen[:3]], sum(errors.values())


def trial(arm, cap, plan, seen, held, trace=None):
    nominees, found = search(arm, cap, plan, seen, trace)
    score = 0
    spent = cap - 12
    for d, eligible in nominees:
        pair = plan.pairs[d]
        outcomes = [int(held[q]) for q in pair]
        credit = int(eligible and all(outcomes))
        score += credit
        spent += 2 * len(outcomes)
        if trace is not None:
            trace.append([spent, "verify" if eligible else "control", d, pair, outcomes, credit])
    verify(spent == cap, "unexpected total budget")
    return score, found


def paired(rows, arm):
    diff = [r["priority"][0] - r[arm][0] for r in rows]
    delta = statistics.fmean(diff)
    margin = 1.96 * statistics.stdev(diff) / math.sqrt(len(diff))
    return {
        "mean_confirmed": statistics.fmean(r[arm][0] for r in rows),
        "mean_search_hits": statistics.fmean(r[arm][1] for r in rows),
        "priority_minus_arm": delta,
        "mc_low": round(delta - margin, 6),
        "mc_high": round(delta + margin, 6),
        "wins": sum(v > 0 for v in diff),
        "ties": diff.count(0),
        "losses": sum(v < 0 for v in diff),
    }


def main(out):
    rows, models, train, hold = load()
    plans = [make_plan(i, train, hold) for i in range(SEEDS)]
    out.mkdir(exist_ok=True, parents=True)
    summary, cases = [], {}
    seed_data = io.StringIO()
    writer = csv.writer(seed_data, lineterminator="\n")
    writer.writerow(["parser", "model", "cap", "seed", *ARMS])
    for strict in (False, True):
        mode = "strict" if strict else "release"
        for model in models:
            seen = hits(rows, model, strict, "explore")
            held = hits(rows, model, strict, "holdout")
            verify(not seen.keys() & held.keys(), "split contamination")
            for cap in BUDGETS:
                results = []
                for seed, plan in enumerate(plans):
                    result = {arm: trial(arm, cap, plan, seen, held) for arm in ARMS}
                    writer.writerow([mode, model, cap, seed, *(result[a][0] for a in ARMS)])
                    if not strict and cap == 120:
                        delta = result["priority"][0] - result["uniform"][0]
                        key = "win" if delta > 0 else "loss" if delta < 0 else "tie"
                        if key not in cases:
                            log = {a: [] for a in ["priority", "uniform"]}
                            for arm in log:
                                trial(arm, cap, plan, seen, held, log[arm])
                            cases[key] = {"seed": seed, "model": model, "result": result, "log": log}
                    results.append(result)
                for arm in ARMS:
                    summary.append(dict(
                        parser=mode, model=model, cap=cap, arm=arm,
                        explore_hits=sum(seen.values()), holdout_hits=sum(held.values()),
                        **paired(results, arm)
                    ))
    with (out / "comparison.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, summary[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(summary)
    with gzip.GzipFile(str(out / "seeds.csv.gz"), "wb", mtime=0) as stream:
        stream.write(seed_data.getvalue().encode())
    (out / "cases.json").write_text(json.dumps(cases, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    main(parser.parse_args().out)
