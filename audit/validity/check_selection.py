"""Read barrier for the implemented scheduler, using only stdlib.

From the project root:
    python audit/validity/check_selection.py --seeds 32
    python -m pytest -q audit/validity/test_selection_guard.py
Optional --scores takes a scores.json from a completed local run (repeatable).
Use --scores-only to skip synthetic worlds when checking such tables.
No generation, decoding or model calls. The unit charged is five replayed
initial/A/B/C/D requests per item. This does not measure wall time or tokens.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, deque
from pathlib import Path
from unittest.mock import patch

EXP = Path(__file__).resolve().parents[1] / "experiment"
sys.path.insert(0, str(EXP))
try:
    import selection as driver
finally:
    sys.path.pop(0)

if Path(driver.__file__).resolve() != EXP / "selection.py":
    raise ImportError("Unexpected scheduler module")
DESIGN = json.loads((EXP / "design.json").read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise AssertionError(message)


class Query:
    """Expose only one keyed read at a time. No bulk iteration or dictionary API."""
    def __init__(self, read):
        self.__getitem_one = read

    def __getitem__(self, key):
        return self.__getitem_one(key)

    def __iter__(self):
        raise AssertionError("Bulk read")


class HoldoutBit:
    """Only the nominated error bit may be tested, and only once."""
    def __init__(self, mask, bit):
        self._mask, self._bit = mask, bit
        self.used = False

    def __and__(self, other):
        require(not self.used and other == self._bit, "Unrequested confirmation type")
        self.used = True
        return self._mask & other

    def __bool__(self):
        raise AssertionError("Unmasked confirmation label")


def checked(arm, cap, plan, train, check, online):
    """Wrap methods without replacing the policy's decisions."""
    allowed = deque()
    verify = deque()
    touched, discovered = set(), set()
    path, bits, hits = [], [], []
    n_train = earned = 0
    locked = False

    class Observed(driver.Chooser):
        def choose(self, *args):
            require(not allowed and not locked, "Unconsumed choice or post-lock selection")
            answer = super().choose(*args)
            g = answer[0]
            allowed.append(plan.decks[g][self.n[g]])
            return answer

        def nominate(self, *args):
            nonlocal locked
            require(not allowed and not locked and not online, "Unexpected lock")
            require(n_train * 5 == cap - 30, "Incorrect discovery budget at lock")
            nominations = super().nominate(*args)
            require(len(set(nominations)) == len(nominations) == 3, "Invalid nominations")
            locked = True
            verify.extend(nominations)
            return nominations

    def discover(sid):
        nonlocal n_train
        require(sid not in touched and allowed and sid == allowed.popleft(),
                "Unselected or repeated search read")
        meta = DESIGN[sid]
        require(meta["check_type"] is None and not locked, "Wrong split or phase")
        touched.add(sid)
        n_train += 1
        mask = train[sid]
        path.append(("train", sid))
        for bit in (0, 1):
            c = 2 * meta["group"] + bit
            if mask & (1 << bit) and c not in discovered:
                discovered.add(c)
                if online:
                    verify.append(c)
        return mask

    def confirm(sid):
        nonlocal earned
        require(not allowed and sid not in touched, "Repeated or concurrent confirmation")
        require(locked or (online and n_train >= 12), "Premature validation read")
        require(verify, "Unnominated validation class")
        meta = DESIGN[sid]
        kind = meta["check_type"]
        c = 2 * meta["group"] + (kind == "C")
        require(kind in ("B", "C") and meta["pair"] == plan.pair and verify[0] == c,
                "Wrong verification pair or target")
        touched.add(sid)
        path.append(("check", sid))
        bit = 1 << (c % 2)
        mask = check[sid]
        bits.append(HoldoutBit(mask, bit))
        hits.append(bool(mask & bit))
        if len(hits) == 2:
            if c in discovered and all(hits):
                earned += 1
            hits.clear()
            verify.popleft()
        return bits[-1]

    with patch.object(driver, "Chooser", Observed):
        result = driver.trial(arm, cap, plan, Query(discover), Query(confirm), online=online)
    require(len(touched) * 5 == cap and not allowed and not hits, "Budget or pair mismatch")
    require(all(b.used for b in bits), "Read without scoring")
    require(online or (locked and not verify and len(bits) == 6), "Incomplete locked plan")
    require((result[0], result[1], result[3]) == (earned, len(discovered), n_train),
            "Counters inconsistent with observed accesses")
    return path


def audit(seeds=32, scores=(), scores_only=False):
    require(seeds > 0, "Need at least one seed")
    archived = {p.parent.name: driver.archive(p) for p in scores}
    require(len(archived) == len(scores) and not set(archived).intersection(driver.WORLDS),
            "Pass distinct archive directory names")
    require(archived or not scores_only, "Need a score table for --scores-only")
    worlds = () if scores_only else driver.WORLDS
    totals = Counter()
    for seed in range(seeds):
        plan = driver.Allocation(seed)
        for world in (*worlds, *archived):
            train, check = archived.get(world) or driver.synthetic(world, seed)
            require(not set(train).intersection(check), "Search/confirmation overlap")
            opposite = {sid: mask ^ 3 for sid, mask in check.items()}
            for cap in driver.CAPS:
                for arm in driver.ARMS:
                    for online in (False, True):
                        path = checked(arm, cap, plan, train, check, online)
                        totals["online" if online else "locked"] += 1
                        totals["primary_item_reads"] += len(path)
                        totals["primary_budget"] += cap
                        if not online:
                            other = checked(arm, cap, plan, train, opposite, False)
                            require(other == path, "Locked path depends on validation outcomes")
                            totals["locked_inversions"] += 1
    return {
        "scheduler_sha256": hashlib.sha256(Path(driver.__file__).read_bytes()).hexdigest(),
        "seeds": [0, seeds - 1], "worlds": worlds, "archives": sorted(archived),
        **({"scores_sha256": {p.parent.name: hashlib.sha256(p.read_bytes()).hexdigest()
                             for p in scores}} if scores else {}),
        "arms": driver.ARMS, "caps": driver.CAPS, "passed": dict(totals),
        "scope": "instrumented trial reads and replay budget, no new inference",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, default=32)
    parser.add_argument("--scores", action="append", type=Path, default=[])
    parser.add_argument("--scores-only", action="store_true")
    args = parser.parse_args()
    print(json.dumps(audit(args.seeds, args.scores, args.scores_only), ensure_ascii=False, indent=2))
