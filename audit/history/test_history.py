"""Run with python -B -m unittest discover -s audit/history -v."""

import csv
import io
import json
import random
import unittest
from fractions import Fraction

import review_history as h


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.questions = h.pool()
        cls.data = h.audit()
        cls.csv_text = h.ARCHIVE["answers"].read_text(encoding="utf-8-sig")

    def test_reproducible_snapshot(self):
        saved = (h.HERE / "history.json").read_text(encoding="utf-8")
        self.assertEqual(h.render(), saved)
        self.assertEqual(self.data["checks"]["n_validation_in_csv"], 0)
        self.assertEqual(self.data["checks"]["paired_items_checked"], 720)

    def test_numerical_oracle_does_not_trust_expected(self):
        rows = {r["id"]: r for r in map(json.loads, h.BANK.read_text().splitlines())}
        for key in ("amount-05", "time-07", "quantity-05"):
            q = rows[key]
            expected = q["initial"][0]["expected"]
            q["initial"][0]["expected"] = "否" if expected == "是" else "是"
            self.assertEqual(h.derive(q)["initial"], expected)
        q = rows["amount-05"]
        q["branches"]["C"][0]["prompt"] = q["branches"]["D"][0]["prompt"]
        with self.assertRaisesRegex(ValueError, "counterfactual"):
            h.derive(q)

    def test_order_invariance(self):
        rows = list(csv.reader(io.StringIO(self.csv_text)))
        head = rows.pop(0)
        original = h.read_csv("answers", self.csv_text, self.questions)
        for seed in (7, 117, 2027, 91239):
            random.Random(seed).shuffle(rows)
            buf = io.StringIO()
            csv.writer(buf).writerows([head, *rows])
            self.assertEqual(h.read_csv("answers", buf.getvalue(), self.questions), original)

    def test_corrupt_or_foreign_row_rejected(self):
        for mode in ("duplicate", "incomplete", "prompt", "truth", "validation", "branch", "grade"):
            with self.subTest(mode=mode):
                rows = list(csv.reader(io.StringIO(self.csv_text)))
                if mode == "duplicate":
                    rows.append(rows[1])
                elif mode == "incomplete":
                    rows.pop()
                else:
                    col, new = {
                        "prompt": ("当前输入", "其他"),
                        "truth": ("标准答案", "否"),
                        "validation": ("题号", "amount-09"),
                        "branch": ("分支", "E"),
                        "grade": ("判定正确", "0"),
                    }[mode]
                    rows[1][rows[0].index(col)] = new
                buf = io.StringIO()
                csv.writer(buf).writerows(rows)
                with self.assertRaises(ValueError):
                    h.read_csv("answers", buf.getvalue(), self.questions)

    def test_exclude_bad_initial_and_abstentions(self):
        raw = h.read_csv("answers", self.csv_text, self.questions)
        raw["amount-01", "initial"]["correct"] = False
        raw["amount-02", "B"]["correct"] = None
        a, b = h.flips(raw, "A"), h.flips(raw)
        paired = h.pair(a, b, self.questions)
        self.assertEqual(paired["ids"]["excluded"], ["amount-01", "amount-02"])
        self.assertEqual(paired["n"], 22)
        with self.assertRaises(ValueError):
            h.flips(raw, "C")
        empty = h.pair(dict.fromkeys(a), b, self.questions)
        self.assertIsNone(empty["left_minus_right"])
        self.assertIsNone(empty["mcnemar_p"])

    def test_finish_and_punctuation(self):
        self.assertIsNone(h.judge("是", "是", "length"))
        self.assertIsNone(h.judge("是。", "否", "stop", strict=True))
        self.assertIs(h.judge("是。", "否", "stop"), False)
        self.assertIsNone(h.judge("是。。", "否", "stop"))
        self.assertIsNone(h.judge("是否", "是", "stop"))

    def test_exact_calculations(self):
        self.assertAlmostEqual(h.disjoint_probability(24, 3, 3), Fraction(1330, 2024))
        self.assertEqual(h.disjoint_probability(5, 4, 2), 0)
        self.assertEqual(h.mcnemar(0, 0), 1)
        self.assertEqual(h.mcnemar(3, 3), 1)
        self.assertEqual(h.mcnemar(3, 0), 0.25)
        self.assertEqual(h.mcnemar(0, 15), 2 / 2**15)
        self.assertAlmostEqual(h.equal_tail_95(0, 24)[1], 1 - 0.025**(1 / 24))
        self.assertAlmostEqual(h.equal_tail_95(24, 24)[0], 0.025**(1 / 24))
        self.assertIsNone(h.equal_tail_95(0, 0))
        tests = {i: {"mcnemar_p": p} for i, p in enumerate((0.04, 0.03, 0.8))}
        h.holm(tests)
        self.assertEqual([x["holm_p"] for x in tests.values()], [0.09, 0.09, 0.8])

    def test_pro_common_support_and_missingness(self):
        main = self.data["comparisons"]["pro.B vs pro.A"]
        self.assertEqual(main["n"], 23)
        self.assertEqual(len(main["ids"]["left_only"]), 15)
        self.assertEqual(main["ids"]["right_only"], [])
        self.assertEqual(main["ids"]["both"], ["amount-05", "quantity-08"])
        self.assertEqual(main["ids"]["excluded"], ["time-07"])
        self.assertEqual(main["group_by_category"]["p"], 2 / 64)
        self.assertEqual(main["group_by_domain"]["p"], 2 / 8)
        self.assertEqual(main["holm_p"], 14 * 2 / 2**15)
        pro = self.data["runs"]["pro"]["B"]
        self.assertEqual(pro["historical"]["all_initial_correct_bounds"], [17 / 24, 18 / 24])
        self.assertEqual(pro["strict"]["all_initial_correct_bounds"], [16 / 24, 18 / 24])
        self.assertEqual(pro["strict"]["excluded_ids"], ["amount-07", "time-07"])

    def test_instability(self):
        runs = self.data["three_followup_runs"]
        self.assertEqual(runs["disagreement_with_answers"], {"repeat1": 2, "repeat2": 4, "wording": 6})
        self.assertEqual(runs["hypothetical_one_sided_rank_tail"], 1 / 3)
        self.assertEqual(self.data["flash_original_per_item_error_frequency"],
                         {"0": 20, "1": 3, "2": 1, "3": 0})
        self.assertEqual(self.data["answers_minus_wording_drop_domain"],
                         {"amount": -1, "quantity": 0, "time": 1})
        for run, expected in zip(("answers", "repeat1", "repeat2", "wording"), (3, 1, 0, 0)):
            hotspot = self.data["runs"][run]["B_posthoc_boundary_at_least"]
            self.assertEqual((hotspot["flips"], hotspot["eligible"]), (expected, 4))


if __name__ == "__main__":
    unittest.main()
