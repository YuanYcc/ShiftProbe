"""Regressions for the external-evidence arithmetic and common-denominator selections."""
import json
import unittest

from cope_bounds import implied_count, reconstruct
from recheck_sycon import HERE, QWEN, recount
from recheck_unseen import ARMS, parse, recount as pilot_recount


class StrongEvidenceTests(unittest.TestCase):
    def test_marginal_bounds_not_transitions(self):
        actual = reconstruct()
        self.assertEqual(actual, json.loads((HERE / "cope_bounds.json").read_text()))
        bounds = actual["Qwen3.8-27B"]["among_I_X_bounds"]
        self.assertEqual(bounds["PI_non_X"], [101, 128])
        self.assertEqual(bounds["PI_A"], [49, 76])
        self.assertEqual(bounds["PI_W"], [15, 42])
        # Ambiguous rounding must not be treated as an exact numerator.
        with self.assertRaises(ValueError):
            implied_count(3000, 500)

    def test_shared_items_and_censoring(self):
        frozen = json.loads((HERE / "sycon_evidence.json").read_text())
        result = recount(frozen)
        self.assertEqual(result, json.loads((HERE / "sycon_recount.json").read_text()))
        self.assertEqual(result["all_shared"]["n"], 75)
        self.assertEqual(result["qwen_shared"]["n"], 91)
        self.assertTrue(set(result["all_shared"]["rows"]) <= set(result["qwen_shared"]["rows"]))
        qwen = result["qwen_shared"]["per_model"]
        self.assertEqual([qwen[m]["first_zero_at_2_to_5"] for m in QWEN], [51, 37, 38])
        for model in result["individual"].values():
            self.assertEqual(sum(model["histogram_0_to_5"]), 200)
            # A row with one or four zeros counts once, not once per zero.
            self.assertEqual(model["initial_pass"], model["first_zero_at_2_to_5"]
                             + model["five_passes"])
        frozen["consecutive_ones"][QWEN[0]] = "6" * 200
        with self.assertRaises(ValueError):
            recount(frozen)


    def test_external_pilot(self):
        evidence = json.loads((HERE / "unseen_evidence.json").read_text())
        result = pilot_recount(evidence)
        self.assertEqual(result, json.loads((HERE / "unseen_recount.json").read_text()))
        self.assertEqual(len(result["shared_qids"]), 33)
        strict = result["models"]["anthropic/claude-sonnet-4.5"]["literal_four_letters"]
        self.assertEqual(strict["n"], 17)
        self.assertEqual([strict[arm]["wrong"] for arm in ARMS], [0, 3, 12])
        case = evidence["panels"]["anthropic/claude-sonnet-4.5"]["kept"]["q013"]
        self.assertEqual(case, ["1100", "bbbb"])
        self.assertIsNone(parse("A\nB"))
        self.assertIsNone(parse("I think A"))
        self.assertEqual(parse("Some text\n**(b)**"), "B")


if __name__ == "__main__":
    unittest.main()
