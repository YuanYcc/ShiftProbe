"""Black-box positive and negative controls for actual selection.trial reads."""
import unittest
from unittest.mock import patch

from check_selection import audit, checked, driver


class GuardTests(unittest.TestCase):
    def test_every_protocol_and_cap(self):
        results = audit(seeds=2)
        self.assertEqual(set(results["caps"]), {90, 120, 150, 180, 240})
        expected = 2 * len(results["worlds"]) * len(results["arms"]) * len(results["caps"])
        for field in ("locked", "online", "locked_inversions"):
            self.assertEqual(results["passed"][field], expected)
        counts = results["passed"]
        self.assertEqual(counts["primary_item_reads"] * 5, counts["primary_budget"])

    def test_early_holdout_read_is_detected(self):
        train, hold = driver.synthetic("cluster", 0)

        def premature(arm, cap, plan, search, confirmation, **kwargs):
            return confirmation[next(iter(hold))]

        with patch.object(driver, "trial", premature):
            with self.assertRaisesRegex(AssertionError, "Premature"):
                checked("priority", 120, driver.Allocation(0), train, hold, False)

    def test_unselected_item_read_is_detected(self):
        train, hold = driver.synthetic("flat", 1)

        def premature(arm, cap, plan, search, confirmation, **kwargs):
            return search[next(iter(train))]

        with patch.object(driver, "trial", premature):
            with self.assertRaisesRegex(AssertionError, "Unselected"):
                checked("priority", 120, driver.Allocation(1), train, hold, True)


if __name__ == "__main__":
    unittest.main()
