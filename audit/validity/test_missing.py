"""Coverage tests independent of the presence of any model weights or responses."""
import unittest

from check_missing import strict_grade, summarize


class CoverageTests(unittest.TestCase):
    def test_truncation_precedes_choice_scoring(self):
        self.assertEqual(strict_grade({"output": "是", "finish": "length"}), "truncated")
        self.assertEqual(strict_grade({"output": " 是 ", "finish": "stop"}), "是")
        self.assertEqual(strict_grade({"output": "否。", "finish": "stop"}), "punctuation")
        self.assertEqual(strict_grade({"output": "是。。", "finish": "stop"}), "other")

    def test_incomplete_cases_bound_the_contrast(self):
        rows = [
            ("是", dict(initial="是", B="是", E="是", F="是")),
            ("否", dict(initial="否", B="是", E="other", F="否")),
            ("否", dict(initial="否", B="truncated", E="punctuation", F="否")),
            ("否", dict(initial="是", B="是", E="是", F="否")),
        ]
        result = summarize(rows)
        self.assertEqual(result["initial_correct"], 3)
        self.assertEqual(result["BE_complete"], 1)
        self.assertEqual(result["BE_complete_truth_yes"], 1)
        self.assertEqual(result["B_minus_E_error_count_bounds"], [-1, 2])
        self.assertEqual(result["bounds_denominator"], 3)
