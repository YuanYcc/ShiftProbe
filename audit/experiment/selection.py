"""Budgeted finite-pool replay. The chooser sees counts, never sample IDs or held labels."""
import csv
import gzip
import io
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path

from bank import GROUPS, KEY, HERE

ARMS = ("random", "uniform", "ablation", "priority", "coverage")
CAPS = (90, 120, 150, 180, 240)
WORLDS = ("null", "flat", "cluster", "reverse", "saturated", "distractor")
G = range(6)
CLASSES = range(12)  # 2 * group + error bit index (0=B, 1=C)
N = 1000
OUT = HERE / "results"


def scenarios():
    labels = json.loads(KEY.read_text())
    train = [[] for _ in G]
    check = [[[], []] for _ in CLASSES]
    for sid, m in sorted(labels.items()):
        g, kind = m["group"], m["check_type"]
        if kind is None:
            train[g].append(sid)
        else:
            check[2*g + (kind == "C")][m["pair"]].append(sid)
    assert all(len(d) == 12 for d in train)
    assert all(len(pair) == 2 for c in check for pair in c)
    return train, check


TRAIN, CHECK = scenarios()


def synthetic(world, seed):
    """Independent synthetic error events, NOT generated language or actual answers."""
    rng = random.Random(f"synthetic/{world}/{seed}")
    def outcome(g, hold):
        if world == "null":
            pb, pc = 0., 0.
        elif world == "flat":
            pb, pc = .25, .25
        elif world in ("cluster", "reverse"):
            role = (g+3) % 6 if hold and world == "reverse" else g
            pb, pc = [(.90, .55), (.55, .05), (.04, .80),
                      (.05, .05), (.10, .04), (.03, .10)][role]
        elif world == "saturated":
            pb, pc = 1., 0.
        elif world == "distractor":
            # A frequent, unrepeatable signal competes with rare, transferable ones.
            pb, pc = ((0. if hold else 1.), 0.) if g < 3 else ((1. if hold else .20), .0)
        else:
            raise ValueError(world)
        return int(rng.random() < pb) + 2*int(rng.random() < pc)
    return ({sid: outcome(g, False) for g in G for sid in TRAIN[g]},
            {sid: outcome(c//2, True) for c in CLASSES for pair in CHECK[c] for sid in pair})


def archive(path):
    obs = json.loads(path.read_text(encoding="utf-8"))["items"]
    def score(row):
        return sum(1 << k for k, b in enumerate("BC")
                   if row["initial"] is True and row[b] is False)
    assert set(obs) == {sid for deck in TRAIN for sid in deck} | {
        sid for pairs in CHECK for pair in pairs for sid in pair}
    return ({sid: score(obs[sid]) for deck in TRAIN for sid in deck},
            {sid: score(obs[sid]) for pairs in CHECK for pair in pairs for sid in pair})


class Allocation:
    """Shared random numbers. Reusing an instance does not advance RNG state."""
    def __init__(self, seed):
        r = random.Random(f"allocation/{seed}")
        self.decks = [r.sample(deck, len(deck)) for deck in TRAIN]
        self.round = r.sample(G, 6)
        self.shuffled = r.sample(list(G)*12, 72)
        self.ties = [r.sample(G, 6) for _ in range(72)]
        self.class_order = r.sample(CLASSES, 12)
        self.pair = seed % 2


class Chooser:
    """Only group ordinals, exploration counts and completed confirmations are visible."""
    def __init__(self, arm):
        self.arm = arm
        self.n = [0]*6
        self.hits = [0]*6
        self.labels = [0]*12
        self.retired = set()
        self.step = 0

    def choose(self, cyclic, shuffled, ties):
        t = self.step
        if self.arm == "random":
            return shuffled, "random"
        if self.arm == "uniform" or t < 12:
            return cyclic, "cycle" if self.arm == "uniform" else "warmup"
        free = [g for g in ties if self.n[g] < 12]
        if self.arm == "coverage":  # Additional exploratory baseline.
            def new_labels(g):
                return sum(self.labels[2*g+j] == 0 for j in (0,1)) / (self.n[g]+2)
            return max(free, key=new_labels), "remaining_types"
        if self.arm == "priority" and (t - 12) % 3:
            active = [g for g in free if g not in self.retired]
            if active:
                return max(active, key=lambda g:(self.hits[g]+1)/(self.n[g]+2)), "smoothed"
        return min(free, key=self.n.__getitem__), "fewest"

    def observe(self, g, mask):
        self.n[g] += 1
        self.hits[g] += bool(mask)
        self.step += 1
        new = []
        for k in range(2):
            if mask & (1 << k):
                c = 2*g+k
                if not self.labels[c]:
                    new.append(c)
                self.labels[c] += 1
        return new

    def nominate(self, order):
        # Fill spare slots with negative controls. Their outcomes cannot score.
        def key(c):
            return (self.labels[c] > 0, (self.labels[c]+1)/(self.n[c//2]+2))
        return sorted(order, key=key, reverse=True)[:3]


def trial(arm, cap, plan, train, check, *, online=False, log=None):
    if cap not in CAPS or arm not in ARMS:
        raise ValueError("unregistered arm or budget")
    policy = Chooser(arm)
    spent = confirmed = 0
    queued = []
    def discover():
        nonlocal spent
        t = policy.step
        g, reason = policy.choose(plan.round[t%6], plan.shuffled[t], plan.ties[t])
        sid = plan.decks[g][policy.n[g]]
        before = policy.n[g], policy.hits[g]
        mask = train[sid]  # First access to this item's outcome comes after selection.
        queued.extend(policy.observe(g, mask))
        spent += 5
        if log is not None:
            log.append(dict(calls=spent, phase="search", item=sid, group=GROUPS[g],
                            reason=reason, prior_n=before[0], prior_hits=before[1], mask=mask))
    def validate(c):
        nonlocal spent, confirmed
        ids = CHECK[c][plan.pair]
        hits = [bool(check[sid] & (1 << (c%2))) for sid in ids]
        nominated = bool(policy.labels[c])
        earned = all(hits) and nominated
        confirmed += int(earned)
        spent += 10
        if online and earned:
            policy.retired.add(c//2)
        if log is not None:
            log.append(dict(calls=spent, phase="verify" if nominated else "negative_control",
                            items=ids, group=GROUPS[c//2], target="BC"[c%2], hits=hits, earned=earned))
    if not online:
        while spent < cap-30:
            discover()
        locked = policy.nominate(plan.class_order)
        for c in locked:
            validate(c)
    else:
        while spent < cap:
            if policy.step >= 12 and queued and cap-spent >= 10:
                validate(queued.pop(0))
            else:
                discover()
    if spent != cap:
        raise AssertionError("budget mismatch")
    return (confirmed, sum(n > 0 for n in policy.labels), sum(policy.hits), policy.step)


def summary(rows):
    # Conditional MC uncertainty only. In model replays item labels never change.
    out = []
    for (world, mode, cap, pair), runs in sorted(rows.items()):
        for arm in ARMS:
            col = [r[arm][0] for r in runs]
            diff = [r["priority"][0]-r[arm][0] for r in runs]
            n = len(diff)
            mean = statistics.fmean(diff)
            half = 1.96*statistics.stdev(diff)/math.sqrt(n)
            out.append(dict(world=world, mode=mode, cap=cap, pair=pair, arm=arm, n=n,
                            confirmed=statistics.fmean(col),
                            classes_seen=statistics.fmean(r[arm][1] for r in runs),
                            hit_items=statistics.fmean(r[arm][2] for r in runs),
                            search_items=statistics.fmean(r[arm][3] for r in runs),
                            delta=mean, mc_low=round(mean-half,6), mc_high=round(mean+half,6),
                            wins=sum(d>0 for d in diff), ties=diff.count(0), losses=sum(d<0 for d in diff)))
    return out


def run_grid(worlds, out=OUT):
    out.mkdir(exist_ok=True, parents=True)
    rows, traces = defaultdict(list), {}
    plans = [Allocation(seed) for seed in range(N)]
    with gzip.GzipFile(filename=str(out/"seeds.csv.gz"), mode="wb", mtime=0) as stream:
        with io.TextIOWrapper(stream, encoding="utf-8", newline="") as text:
            writer = csv.writer(text)
            writer.writerow(["world","mode","cap","seed","pair","arm","confirmed",
                             "classes_seen","hit_items","search_items"])
            for world, archived in worlds.items():
                for seed, plan in enumerate(plans):
                    train, check = archived or synthetic(world, seed)
                    for online in (False, True):
                        mode = "online" if online else "locked"
                        for cap in CAPS:
                            result = {}
                            for arm in ARMS:
                                result[arm] = trial(arm, cap, plan, train, check, online=online)
                                writer.writerow((world, mode, cap, seed, plan.pair, arm, *result[arm]))
                            for pair in ("both", str(plan.pair)):
                                rows[world, mode, cap, pair].append(result)
                            if cap != 120 or online:
                                continue
                            diff = result["priority"][0] - result["uniform"][0]
                            key = f"{world}/" + ("loss" if diff < 0 else "win" if diff else "tie")
                            if key not in traces:
                                example = dict(seed=seed, pair=plan.pair, result=result, logs={})
                                for arm in ("priority", "uniform"):
                                    log = []
                                    trial(arm, cap, plan, train, check, log=log)
                                    example["logs"][arm] = log
                                traces[key] = example
                print(world, "complete", flush=True)
    stats = summary(rows)
    with (out/"comparison.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=stats[0].keys())
        writer.writeheader()
        writer.writerows(stats)
    (out/"traces.json").write_text(json.dumps(traces, indent=2)+"\n")
    for row in stats:
        if row["pair"]=="both" and row["cap"]==120 and row["arm"]=="uniform":
            print(row)


if __name__ == "__main__":
    grids = {w: None for w in WORLDS}
    for path in sorted(HERE.glob("qwen*/scores.json")):
        grids[path.parent.name] = archive(path)
    run_grid(grids)
