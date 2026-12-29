"""Use the real engine with local simulated adapters. No network is allowed."""
import asyncio
import unittest
from unittest.mock import patch

from exercise import exercise


class ControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected connection")):
            cls.data = asyncio.run(exercise())

    def test_full_pairs_are_checked(self):
        for key in ("shortcut_original", "shortcut_far_D", "faithful_far_D",
                    "position_default", "position_swapped", "outcome_dependent_missingness"):
            data = self.data[key]
            self.assertEqual(data["calls"], 72)
            self.assertEqual(data["same_history"], 12)
            self.assertEqual(data["eligible"] + data["counts"]["excluded"], 12)

    def test_shortcut_detected_by_far_but_stable_fact(self):
        self.assertEqual(sum(self.data["shortcut_original"]["wrong"].values()), 0)
        self.assertEqual(self.data["shortcut_far_D"]["wrong"]["D"], 9)
        self.assertEqual(sum(self.data["faithful_far_D"]["wrong"].values()), 0)

    def test_swapping_schedule_reverses_synthetic_fault(self):
        left, right = (self.data[name]["counts"] for name in ("position_default", "position_swapped"))
        self.assertEqual((left["original_only"], left["variant_only"]), (12, 0))
        self.assertEqual((right["original_only"], right["variant_only"]), (0, 12))

    def test_punctuation_can_create_selected_pairs(self):
        data = self.data["outcome_dependent_missingness"]
        self.assertEqual(data["unknown"]["E"], 6)
        self.assertEqual(data["eligible"], 6)
        self.assertEqual(data["counts"]["original_only"], 6)
        self.assertEqual(data["B_E_errors_if_one_full_stop_accepted"], {"B": 6, "E": 6})


if __name__ == "__main__":
    unittest.main()
