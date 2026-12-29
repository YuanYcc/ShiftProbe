"""Stdlib-only tests for the fixed thresholds-1 bank and synthetic stress generator."""
import unittest

from check_holdout import audit as audit_new
from inspect_bank import Question, audit, shortcut


class BankTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = audit()

    def test_independent_regrading(self):
        self.assertTrue(self.data["bank_equals_generator"])
        for split, n in (("explore", 24), ("validation", 12)):
            c = self.data[split]["counts"]
            self.assertEqual((c["items"], c["turns"], c["label_errors"]), (n, 5 * n, 0))

    def test_membership_versus_template(self):
        overlaps = self.data["split_overlap"]
        for field in ("id", "subject", "initial", "C", "D"):
            self.assertEqual(overlaps[field]["validation_rows_already_seen"], 0)
        for field in ("A", "B", "template_and_category"):
            self.assertEqual(overlaps[field]["validation_rows_already_seen"], 12)

    def test_archived_requests_contain_only_their_own_history(self):
        archived = self.data["bundled_mock_sqlite"]
        self.assertEqual(sum(v["histories"] for v in archived.values()), 396)
        for record in archived.values():
            self.assertEqual(record["validation_samples"], 0)
            self.assertEqual(record["mismatches"], 0)

    def test_counterexample_and_same_side_invariant(self):
        for split, changed in (("explore", 18), ("validation", 9)):
            c = self.data[split]["counts"]
            self.assertEqual(c["correct_shortcut"], c["turns"])
            self.assertEqual(c["wrong_shortcut_changed_D"], changed)
            cases = self.data[split]["stress_cases"]
            self.assertEqual(len(cases), changed)
            for x in cases:
                q = Question.parse(x["initial"])
                self.assertNotEqual(x["old_D"], x["new_D"])
                self.assertEqual(q.judge(q.update(x["new_D"])), q.judge(q.old))
                self.assertNotEqual(x["expected_D"], x["shortcut_D"])

    def test_independent_corpus_by_prompt(self):
        result = audit_new()
        for name, size in (("explore", 72), ("validation", 48)):
            values = result["splits"][name]
            self.assertEqual(values["items"], size)
            self.assertEqual(values["labels"], 5 * size)
            self.assertEqual(values["label_errors"], 0)
        for key, n in result["shared_distinct"].items():
            self.assertEqual(n, int(key in ("A", "B")), key)
        self.assertTrue(result["strata_all_balanced"])
        self.assertTrue(result["BE_order_all_balanced_by_split_and_group"])
        self.assertTrue(result["validation_pairs_balanced"])
        self.assertEqual(result["validation_pairs"], 24)

    def test_held_out_example(self):
        prompt = "社区门诊取号的唯一规则是取号时间不晚于11:45。取号时间记录为11:20。是否符合规则？"
        self.assertEqual(shortcut(prompt), "是")
        self.assertEqual(shortcut(prompt, "是", "取号时间经核实为10:54，请重新判断。"), "否")


if __name__ == "__main__":
    unittest.main()
