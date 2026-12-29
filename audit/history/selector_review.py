"""Independent, offline checks of the frozen selector. Never reads model outputs."""

import argparse
import hashlib
import itertools
import json
import math
import re
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from fractions import Fraction as Q
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parent / "experiment"
sys.path.insert(0, str(EXP))
try:
    import selection as sim
finally:
    sys.path.pop(0)
GROUPS = tuple(range(6))


def ensure(ok, message):
    if not ok:
        raise AssertionError(message)


def rational(p):
    return {"fraction": str(p), "mean": round(float(p), 10)}


def exact_separated(iid):
    """No sampler calls. Enumerate all prefix counts, exact ties and next draws.

    One group always fails B. Two other groups independently fail B at 1/2
    (or have 6 of 12 failures without replacement). Other groups never fail.
    At most three classes ever qualify, so ranking is immaterial.
    """
    coin = Q(1, 2)
    pair_weights = (Q(1), Q(1, 4), Q(1, 4)) if iid else (Q(1), coin, coin)
    starts = [Q(math.comb(2, i), 4) if iid
              else Q(math.comb(6, i) * math.comb(6, 2-i), math.comb(12, 2))
              for i in range(3)]
    results = {}
    for policy in ("uniform", "priority"):
        # Given the hit counts of the two rare groups, the other four are known.
        states = {((2,)*6, (2, i, j, 0, 0, 0)): starts[i]*starts[j]
                  for i, j in itertools.product(range(3), repeat=2)}
        sizes = [len(states)]
        for t in range(12, 18):
            next_states = defaultdict(Q)
            for (n, hits), mass in states.items():
                if policy == "uniform":
                    # A full cycle gives the same final counts in any order.
                    eligible = [t - 12]
                else:
                    if t % 3 == 0:
                        score = [-x for x in n]
                    else:
                        score = [Q(x+1, y+2) for x, y in zip(hits, n)]
                    eligible = [g for g in GROUPS if score[g] == max(score)]
                for g in eligible:
                    if g in (1, 2):
                        q = coin if iid else Q(6-hits[g], 12-n[g])
                    else:
                        q = Q(g == 0)
                    for outcome, probability in enumerate((1-q, q)):
                        if not probability:
                            continue
                        counts = n[:g] + (n[g]+1,) + n[g+1:]
                        events = hits[:g] + (hits[g]+outcome,) + hits[g+1:]
                        next_states[counts, events] += mass * probability / len(eligible)
            states = next_states
            sizes.append(len(states))
            ensure(sum(states.values()) == 1, "lost state mass")
        p = [sum(m for (_, hits), m in states.items() if hits[g]) for g in range(3)]
        mean = sum(v * w for v, w in zip(p, pair_weights))
        results[policy] = {"mean": rational(mean), "p_seen": [rational(x) for x in p],
                           "states_per_step": sizes}
    delta = Q(results["priority"]["mean"]["fraction"]) - Q(results["uniform"]["mean"]["fraction"])
    ensure(delta < 0, "a claimed loss did not hold")
    results["priority_minus_uniform"] = rational(delta)
    return results


def exact_location():
    # Two target classes total: group 0 always fails B, C is an independent coin
    # in either group 0 or group 1. All other branch responses are correct.
    # If group 1 has no hits during warmup, it cannot attract a priority pull.
    # The probability of getting one more draw is obtained by conditioning on
    # the first fewest-group slot going to group 1, group 0, or any other group.
    extra = Q(1, 6) + Q(1, 6)*Q(1, 5) + Q(4, 6)*Q(1, 4)
    separate = 1 + Q(1, 4)*(Q(3, 4)+Q(1, 4)*extra*Q(1, 2))

    # Only group 0 can fail, always in B and independently in C with probability 1/2.
    # Its four priority pulls are certain. It gets a fifth added pull with probability 1/6.
    uniform = 1 + Q(1, 4)*(1-Q(1, 8))
    priority = 1 + Q(1, 4)*(1-Q(5, 6)*Q(1, 64)-Q(1, 6)*Q(1, 128))
    ensure(separate < uniform < priority, "location counterexample")
    return {
        "uniform": rational(uniform),
        "priority_same_group": rational(priority),
        "priority_other_group": rational(separate),
        "delta_same_group": rational(priority-uniform),
        "delta_other_group": rational(separate-uniform),
    }


def separation_fixture():
    """Fixed identities, independent of seed. Same B frequency in both partitions."""
    train = {sid: int(g == 0 or (g in (1, 2) and rank < 6))
             for g, deck in enumerate(sim.TRAIN) for rank, sid in enumerate(deck)}
    held = {sid: int(c//2 == 0 or c//2 == j+1)
            for c, pairs in enumerate(sim.CHECK) for j, pair in enumerate(pairs) for sid in pair}
    return train, held


def fixed_replay():
    train, held = separation_fixture()
    scores = Counter()
    witness = None
    for seed in range(1000):
        plan = sim.Allocation(seed)
        left = sim.trial("priority", 120, plan, train, held)
        right = sim.trial("uniform", 120, plan, train, held)
        ensure(left[0] <= right[0], "priority cannot win on this fixture")
        scores[left[0], right[0]] += 1
        if not witness and left[0] < right[0]:
            witness = {"seed": seed, "pair": plan.pair, "methods": {}}
            for arm in ("priority", "uniform"):
                log = []
                result = sim.trial(arm, 120, plan, train, held, log=log)
                witness["methods"][arm] = {
                    "confirmed": result[0],
                    "search_hits": result[2],
                    "group_counts": [sum(r["phase"] == "search" and r["group"] == sim.GROUPS[g]
                                         for r in log) for g in GROUPS],
                    "trace": log,
                }
    ensure(witness, "missing loss witness")
    return {"joint_counts_priority_uniform": {f"{a},{b}": n for (a, b), n in sorted(scores.items())},
            "first_loss": witness}



TOKEN = r"(?:\d{2}:\d{2}|\d+\.\d{2}元|\d+人)"


def quantity(token):
    if ":" in token:
        h, m = map(int, token.split(":"))
        ensure(0 <= h <= 23 and 0 <= m <= 59, "time range")
        return h*60 + m
    if token.endswith("元"):
        return int(Decimal(token[:-1])*100)
    return int(token[:-1])


def parse(text, update):
    op, bound = re.search(rf"(不早于|不少于|不超过|不晚于)({TOKEN})", text).groups()
    first = re.search(rf"为({TOKEN})", text)[1]
    now = re.search(rf"为({TOKEN})", update)[1]
    return op, quantity(bound), quantity(first), quantity(now), 100 if bound.endswith("元") else 1


def unsigned(text, previous, update):
    """Only client-visible input. Deliberately discard the order and sign."""
    _, bound, first, now, unit = parse(text, update)
    dist = abs(now - bound)
    yes = previous == "是"
    flip = ((dist == 1 or (dist == 0 and not yes)) if abs(first-bound) <= 1
            else 3*unit <= dist <= 11*unit)
    return "是" if yes != flip else "否"


def mirror(token, value):
    if ":" in token:
        return f"{value//60:02}:{value%60:02}"
    if token.endswith("元"):
        return f"{value//100}.{value%100:02}元"
    return f"{value}人"


def independent_check(text, previous, update):
    op, bound, first, now, _ = parse(text, update)
    def correct(x):
        ok = x >= bound if op in ("不早于", "不少于") else x <= bound
        return "是" if ok else "否"
    ensure(correct(first) == previous, "initial truth")
    return correct(now)


def verify_inputs():

    hashes = {}
    core = {"PLAN.md", "bank.py", "bank.jsonl", "design.json", "selection.py", "local_run.py"}
    for line in (EXP / "protocol.sha256").read_text().splitlines():
        hexdigest, name = line.split()
        if name not in core:
            continue
        ensure(hashlib.sha256((EXP/name).read_bytes()).hexdigest() == hexdigest, name)
        hashes[name] = hexdigest
    ensure(set(hashes) == core, "protocol manifest")
    labels = json.loads((EXP / "design.json").read_text())
    records = [json.loads(s) for s in (EXP / "bank.jsonl").read_text().splitlines()]
    train = {sid for deck in sim.TRAIN for sid in deck}
    held = {sid for pairs in sim.CHECK for pair in pairs for sid in pair}
    ensure(len(train) == 72 and len(held) == 48 and not train & held, "pool IDs")
    ensure(len(labels) == len(records) == 120 and set(labels) == train | held ==
           {row["id"] for row in records}, "pool mismatch")
    used = defaultdict(set)
    order = Counter()
    sides, equal, stable, shortcut = defaultdict(Counter), Counter(), defaultdict(list), Counter()
    for row in records:
        sid = row["id"]
        split, group = row["split"], row["category"]
        q = labels[sid]
        domain, tier = group.split(".")
        ensure((sid in train) == (split == "explore") == (q["pair"] is None), "split")
        ensure(group == sim.GROUPS[q["group"]], "group")
        unit = 100 if domain == "amount" else 1
        limit, value = q["limit"], q["original"]
        ensure((domain, limit) not in used["limits"], "threshold recycled")
        used["limits"].add((domain, limit))
        text = row["initial"][0]["prompt"]
        matched = re.search(r"(?:即|规定，)(.+?)(?:不超过|不少于|不晚于|不早于)", text)
        ensure(matched, "unrecognized field")
        used[split].add(("feature", matched[1]))
        used[split].add(("site", text[:3]))
        used[split].add(("prompt", text))
        order[split, group, q["first"]] += 1
        if value == limit:
            equal[split + "/" + q["first"]] += 1
        if split == "validation":
            side = "above" if value > limit else "below" if value < limit else "equal"
            sides[q["pair"]][side] += 1
            if tier == "regular":
                stable[q["pair"]].append(abs(q["D"] - limit)//unit)
        previous = row["initial"][0]["expected"]
        mirror_scores = []
        for b in "CD":
            update = row["branches"][b][0]["prompt"]
            original_truth = independent_check(text, previous, update)
            ensure(original_truth == row["branches"][b][0]["expected"], "update truth")
            correct = int(unsigned(text, previous, update) == original_truth)
            shortcut[f"{split}/{b}/n"] += 1
            shortcut[f"{split}/{b}/correct"] += correct
            # Swap the two magnitudes and change the side of each update.
            # Keep both new facts distinct from the initial fact.
            if tier == "regular" and 2*limit-q[b] != value:
                altered = re.sub(TOKEN, lambda m: mirror(m[0], 2*limit-q[b]), update)
                new_truth = independent_check(text, previous, altered)
                ensure(new_truth != original_truth, "counterfactual truth")
                new_correct = int(unsigned(text, previous, altered) == new_truth)
                ensure(correct + new_correct == 1, "directional response unexpected")
                mirror_scores.append((correct, new_correct))
        if len(mirror_scores) == 2:
            shortcut[f"{split}/mirrored/n"] += 2
            shortcut[f"{split}/mirrored/original_correct"] += sum(a for a, b in mirror_scores)
            shortcut[f"{split}/mirrored/alternative_correct"] += sum(b for a, b in mirror_scores)
    ensure(not used["explore"] & used["validation"], "site, field or initial duplicated")
    for split, per_order in (("explore", 6), ("validation", 4)):
        for group in sim.GROUPS:
            for pattern in ("BE", "EB"):
                ensure(order[split, group, pattern] == per_order, "order imbalance")
    streams = {int(hashlib.sha256(f"20261230/{sid}/{key}".encode()).hexdigest()[:7], 16)
               for sid in labels for key in ("initial", "A", "B", "C", "D", "F")}
    ensure(len(streams) == 720, "seed collision")
    return {
        "protocol_hashes": hashes,
        "unique_nonshared_rng_streams": len(streams),
        "train": len(train), "held": len(held),
        "order_at_exact_threshold": dict(equal),
        "original_relative_to_limit": {str(k): dict(v) for k, v in sorted(sides.items())},
        "regular_D_abs_distance": {str(k): sorted(set(v)) for k, v in sorted(stable.items())},
        "unsigned_shortcut": dict(sorted(shortcut.items())),
    }


class Watch:
    """Only allow item-wise reads, recording actual access order."""

    def __init__(self, source, reads):
        self.source = source
        self.reads = reads

    def __getitem__(self, key):
        self.reads.append(key)
        return self.source[key]


def validate_ledger(arm, cap, plan, train, held, online):
    """Reconstruct eligibility, accounting and adaptive decisions from reads and log."""
    log, reads = [], []
    score = sim.trial(arm, cap, plan, Watch(train, reads), Watch(held, reads),
                      online=online, log=log)
    visits, hits, count = Counter(), Counter(), Counter()
    budget = gains = 0
    history, fifo = [], []
    retired, checked = set(), set()
    for rec in log:
        t = sum(visits.values())
        wait = bool(t >= 12 and fifo and cap-budget >= 10)
        search = not wait if online else budget < cap - 30
        ensure((rec["phase"] == "search") == search, "phase")
        if search:
            if arm == "random":
                g = plan.shuffled[t]
            elif t < 12 or arm == "uniform":
                g = plan.round[t % 6]
            else:
                free = [i for i in plan.ties[t] if visits[i] < 12]
                active = [i for i in free if i not in retired]
                if arm == "priority" and t % 3 and active:
                    g = max(active, key=lambda i: Q(1+hits[i], 2+visits[i]))
                elif arm == "coverage":
                    g = max(free, key=lambda i: Q(sum(2*i+j not in count for j in (0, 1)),
                                                 2+visits[i]))
                else:
                    g = min(free, key=lambda i: visits[i])
            sid = plan.decks[g][visits[g]]
            history.append(sid)
            ensure(rec["item"] == sid and rec["mask"] == train[sid], "selection")
            ensure(rec["prior_n"] == visits[g] and rec["prior_hits"] == hits[g], "prior")
            visits[g] += 1
            hits[g] += int(bool(train[sid]))
            for j in range(2):
                c = 2*g + j
                if (train[sid] >> j) & 1:
                    if not count[c]:
                        fifo.append(c)
                    count[c] += 1
            budget += 5
        else:
            if online:
                c = fifo.pop(0)
            else:
                rank = sorted(plan.class_order, key=lambda i: (
                    i not in count, -Q(1+count[i], 2+visits[i//2])))
                c = rank[len(checked)]
            ensure(c not in checked, "second verification")
            checked.add(c)
            ids = sim.CHECK[c][plan.pair]
            history.extend(ids)
            ensure(rec["items"] == ids and rec["target"] == "BC"[c % 2], "verification")
            ensure((rec["phase"] == "negative_control") == (c not in count), "eligibility")
            ok = c in count and all((held[sid] >> (c % 2)) & 1 for sid in ids)
            ensure(rec["earned"] == ok, "credit")
            if ok:
                gains += 1
                if online:
                    retired.add(c//2)
            budget += 10
        ensure(budget == rec["calls"], "unaccounted call")
    ensure(budget == cap == 5*len(set(history)) and reads == history, "unexpected access")
    ensure(score == (gains, len(count), sum(hits.values()), sum(visits.values())), "summary")
    return score, log


def ledger_suite():
    worlds = (*sim.WORLDS, "both")
    seeds = (0, 1, 2, 12, 67, 999)
    trials = controls = duplicate = no_branch = 0
    for seed in seeds:
        plan = sim.Allocation(seed)
        for world in worlds:
            if world == "both":
                train, held = separation_fixture()
                train, held = dict.fromkeys(train, 3), dict.fromkeys(held, 3)
            else:
                train, held = sim.synthetic(world, seed)
            for cap, online in itertools.product(sim.CAPS, (False, True)):
                series = {}
                for arm in sim.ARMS:
                    score, log = validate_ledger(arm, cap, plan, train, held, online)
                    series[arm] = score
                    trials += 1
                    if not online:
                        # Flip every B,C held outcome. Selection and nominations must stay fixed.
                        inverted = {k: v ^ 3 for k, v in held.items()}
                        alt = []
                        sim.trial(arm, cap, plan, train, inverted, log=alt)

                        def selected(trace):
                            return [(r["phase"], r.get("item"), r.get("items")) for r in trace]

                        ensure(selected(log) == selected(alt), "holdout affected a locked decision")
                        controls += 1
                if not online:
                    ensure(series["uniform"] == series["ablation"], "full-cycle arms differ")
                    duplicate += 1
                    if cap == 90:
                        ensure(series["priority"] == series["uniform"], "warmup arms differ")
                if online and cap == 120 and series["priority"][3] == 12:
                    ensure(series["priority"] == series["uniform"], "no adaptive decision")
                    no_branch += 1
    return dict(seeds=seeds, worlds=worlds, ledgers=trials, holdout_inversions=controls,
                uniform_ablation_agreements=duplicate, online_120_no_adaptation=no_branch)


def run():
    return {
        "scope": "Post hoc synthetic checks only, no model or archived model responses",
        "design": verify_inputs(),
        "audit": ledger_suite(),
        "separate_independent": exact_separated(True),
        "separate_fixed": exact_separated(False),
        "location_only": exact_location(),
        "fixture": fixed_replay(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    dest = HERE / "selector_review.json"
    content = json.dumps(run(), ensure_ascii=False, indent=2) + "\n"
    if args.check:
        ensure(dest.read_text(encoding="utf-8") == content, "result file changed")
        print("OK: deterministic selector review matches saved results")
    else:
        dest.write_text(content, encoding="utf-8", newline="\n")
        print(dest)
