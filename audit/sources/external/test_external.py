"""Offline checks for the external replay, including an explicit sensitivity rerun."""
import csv
import gzip
import unittest
from collections import Counter, defaultdict

from replay import ARMS, BUDGETS, HERE, SEEDS, hits, load, make_plan, trial


class Access(dict):
    def __init__(self, table):
        super().__init__(table)
        self.visits = []

    def __getitem__(self, key):
        self.visits.append(key)
        return super().__getitem__(key)


class ExternalReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.models, cls.train, cls.hold = load()
        cls.ex = hits(cls.rows, "mini", False, "explore")
        cls.val = hits(cls.rows, "mini", False, "holdout")

    def test_strict_and_broad_events(self):
        codes = ("CW", "cW", "Cw", "cw", "CC", "CR", "UW", "WR", "WW", "WC", "CU", "RW")
        rows = [{"id": c, "m": c, "split": "explore"} for c in codes]
        for strict, n in ((True, 1), (False, 4)):
            events = hits(rows, "m", strict, "explore")
            self.assertEqual([c for c in codes if events[c]], list(codes[:n]))

    def test_budget_no_replacement_no_peeking(self):
        for s in (0, 34, 514, 999):
            plan = make_plan(s, self.train, self.hold)
            for arm in ARMS:
                for cap in BUDGETS:
                    seen, held = Access(self.ex), Access(self.val)
                    trial(arm, cap, plan, seen, held)
                    self.assertEqual(len(seen.visits), cap // 2 - 6)
                    self.assertEqual(len(held.visits), 6)
                    self.assertEqual(len(set(seen.visits + held.visits)), cap // 2)
                    inverted = Access({q: not flag for q, flag in self.val.items()})
                    repeat = Access(self.ex)
                    trial(arm, cap, plan, repeat, inverted)
                    self.assertEqual(repeat.visits, seen.visits)
                    self.assertEqual(inverted.visits, held.visits)

    def test_warmup_and_no_credit_for_negative_controls(self):
        plan = make_plan(7, self.train, self.hold)
        never = dict.fromkeys(self.ex, False)
        always = dict.fromkeys(self.val, True)
        for arm in ARMS:
            log = []
            self.assertEqual(trial(arm, 120, plan, never, always, log), (0, 0))
            if arm != "random":
                groups = Counter(r[2].rsplit("_", 1)[0] for r in log[:16])
                self.assertEqual(groups, dict.fromkeys(self.train, 2))
            self.assertTrue(all(entry[1] == "control" for entry in log[-3:]))

    def test_saved_averages_against_seeds(self):
        groups = defaultdict(list)
        with gzip.open(HERE / "seeds.csv.gz", "rt", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                groups[r["parser"], r["model"], r["cap"]].append(r)
        self.assertEqual(len(groups), len(BUDGETS) * len(self.models) * 2)
        for records in groups.values():
            self.assertEqual([int(r["seed"]) for r in records], list(range(SEEDS)))
        with (HERE / "comparison.csv").open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                arm = row["arm"]
                col = groups[row["parser"], row["model"], row["cap"]]
                self.assertEqual(sum(int(r[arm]) for r in col) / SEEDS, float(row["mean_confirmed"]))
                d = [int(r["priority"]) - int(r[arm]) for r in col]
                self.assertEqual(sum(d) / SEEDS, float(row["priority_minus_arm"]))
                self.assertEqual(d.count(0), int(row["ties"]))

    def test_isolated_hit_sensitivity_direct_replay(self):
        changed = self.val.copy()
        self.assertTrue(changed["causal_reasoning_60"])
        changed["causal_reasoning_60"] = False
        with (HERE / "one_hit_removed.csv").open(encoding="utf-8") as f:
            saved = next(
                r for r in csv.DictReader(f)
                if (r["model"], r["cap"], r["masked_hit"]) == ("mini", "120", "causal_reasoning_60")
            )
        counts = Counter()
        for seed in range(SEEDS):
            plan = make_plan(seed, self.train, self.hold)
            for arm in ARMS:
                counts[arm] += trial(arm, 120, plan, self.ex, changed)[0]
        for arm in ARMS:
            self.assertEqual(counts[arm] / SEEDS, float(saved[arm]))
        self.assertLess(counts["priority"], counts["uniform"])


if __name__ == "__main__":
    unittest.main()
