from __future__ import annotations

import unittest
from pathlib import Path

from agentlab.runner import RunConfig, Runner, summarize
from agentlab.tasks import load_tasks


class RunnerTests(unittest.TestCase):
    def test_oracle_and_wrong_full_suite(self):
        cfg = RunConfig(
            tasks_dir=Path("tasks/v1"),
            model="mock:oracle",
            repeats=1,
            concurrency=2,
            run_id="test-oracle-suite",
        )
        summary = Runner(cfg).run()
        stats = summarize(summary["records"])
        self.assertEqual(stats["tasks"], len(load_tasks("tasks/v1")))
        self.assertEqual(stats["pass_at_1"], 1.0)
        self.assertEqual(stats["errors"], 0)

        cfg_wrong = RunConfig(
            tasks_dir=Path("tasks/v1"),
            model="mock:wrong",
            repeats=1,
            concurrency=2,
            run_id="test-wrong-suite",
        )
        summary_wrong = Runner(cfg_wrong).run()
        stats_wrong = summarize(summary_wrong["records"])
        self.assertEqual(stats_wrong["pass_at_1"], 0.0)


if __name__ == "__main__":
    unittest.main()
