from __future__ import annotations

import unittest

from agentlab.stats import bootstrap_ci, mcnemar_exact, paired_diff_ci, pass_at_k, pass_hat_k


def rec(task, verdict, repeat=0):
    return {"task_id": task, "verdict": verdict, "repeat": repeat}


class StatsTests(unittest.TestCase):
    def test_pass_hat_and_at_k(self):
        records = [
            rec("A", "pass", 0),
            rec("A", "pass", 1),
            rec("B", "pass", 0),
            rec("B", "fail", 1),
        ]
        self.assertEqual(pass_hat_k(records), 0.5)
        self.assertEqual(pass_at_k(records), 1.0)

    def test_error_counts_as_not_pass(self):
        records = [rec("A", "error"), rec("A", "pass")]
        self.assertEqual(pass_hat_k(records), 0.0)
        self.assertEqual(pass_at_k(records), 1.0)

    def test_bootstrap_ci_bounds(self):
        lo, hi = bootstrap_ci([0.0, 1.0, 1.0, 0.0], n_boot=2000)
        self.assertLessEqual(lo, 0.5)
        self.assertGreaterEqual(hi, 0.5)
        self.assertGreaterEqual(lo, 0.0)
        self.assertLessEqual(hi, 1.0)

    def test_paired_diff_ci(self):
        a = {"T1": 1.0, "T2": 1.0, "T3": 0.0, "T4": 0.0}
        b = {"T1": 0.0, "T2": 1.0, "T3": 1.0, "T4": 0.0}
        diff, lo, hi = paired_diff_ci(a, b, n_boot=2000)
        self.assertAlmostEqual(diff, 0.0)
        self.assertLessEqual(lo, 0.0)
        self.assertGreaterEqual(hi, 0.0)

    def test_mcnemar(self):
        self.assertAlmostEqual(mcnemar_exact(5, 0), 0.0625)
        self.assertEqual(mcnemar_exact(0, 0), 1.0)


if __name__ == "__main__":
    unittest.main()
