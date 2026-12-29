"""Run python -B -m unittest discover -s audit/history -p test_polarity.py."""

import unittest

import polarity as p


def item(label, a, b, *, initial=True, c=True, d=True):
    return label, {"initial": initial, "A": a, "B": b, "C": c, "D": d}


class PolarityTests(unittest.TestCase):
    def test_initial_truth_and_both_discordance_directions(self):
        cases = [item(label, a, b) for label in p.BINARY
                 for a, b in [(True, True), (True, False), (False, True), (False, False)]]
        strata = p.count(dict(enumerate(cases)))
        for r in strata.values():
            self.assertEqual([r[k] for k in ("a_only", "b_only", "both", "neither")], [1]*4)
            self.assertEqual((r["A_yes"], r["B_yes"], p.delta(r)), (2, 2, 0))

    def test_perfect_constant_answer_can_mimic_shift(self):
        # A always says no, B always says yes. The imbalance alone changes the sign.
        for n_yes, n_no in [(5, 2), (1, 2)]:
            entries = [item("是", False, True)] * n_yes + [item("否", True, False)] * n_no
            out = p.pooled(p.count(dict(enumerate(entries))))
            self.assertEqual(out["constant_yes"], 0)
            self.assertEqual(out["constant_no"], len(entries))
            self.assertAlmostEqual(out["raw"], (n_no-n_yes) / len(entries))
            self.assertEqual(out["balanced"], 0)

    def test_copy_and_reverse_are_distinct(self):
        cases = {i: item(y, False, False) for i, y in enumerate(p.BINARY)}
        out = p.pooled(p.count(cases))
        self.assertEqual((out["copy_A"], out["reverse"], out["keep"]), (0, 0, 2))
        self.assertEqual((out["constant_yes"], out["constant_no"]), (1, 1))

    def test_no_denominator_invented(self):
        cases = [item("否", None, False), item("否", True, None),
                 item("否", True, False, initial=False), item("否", True, False, c=None),
                 item("否", True, False, d=False)]
        strata = p.count(dict(enumerate(cases)))
        self.assertEqual(strata["否"]["controls"], 2)
        self.assertEqual(strata["否"]["n"], 0)
        self.assertIsNone(p.pooled(strata)["raw"])
        self.assertIsNone(p.pooled(p.count({0: item("是", True, True)}))["balanced"])
        self.assertEqual(p.pp(None), "—")

    def test_malformed_input_raises(self):
        with self.assertRaises(ValueError):
            p.count({0: item("是", True, 0)})
        with self.assertRaises(ValueError):
            p.unique([("id", "A"), ("id", "B")])
        wrong = {b: {"expected": "是"} for b in p.KEYS}
        wrong["B"]["expected"] = wrong["C"]["expected"] = "否"
        with self.assertRaises(ValueError):
            p.truth(wrong)

    def test_archived_coordinates_and_dynamic_local_summaries(self):
        groups = {(section, name): p.count(data) for section, name, data in p.panels()}
        pro = groups["历史", "pro"]
        self.assertEqual([(r["n"], r["b_only"], r["a_only"]) for r in pro.values()],
                         [(11, 5, 0), (11, 10, 0)])
        self.assertEqual(p.pooled(pro)["constant_yes"], 7)
        self.assertEqual(p.pooled(groups["历史", "pro 严格"])["n"], 21)
        for path in (p.ROOT / "audit/experiment").glob("qwen*/scores.json"):
            for section, n in (("本地全题", 120), ("本地留出", 48)):
                rows = groups[section, path.parent.name]
                self.assertEqual(sum(x["total"] for x in rows.values()), n)
                for x in rows.values():
                    self.assertEqual(sum(x[k] for k in ("a_only", "b_only", "both", "neither")),
                                     x["n"])


if __name__ == "__main__":
    unittest.main()
