from __future__ import annotations

import unittest

from agentlab.env import TaskEnv
from agentlab.graders import _answer_checks, _is_subsequence, _rows_match, grade
from agentlab.llm import ScriptedLLM
from agentlab.tasks import load_tasks
from agentlab.trace import Tracer
from agentlab.agent import run_task
from pathlib import Path


class AnswerCheckTests(unittest.TestCase):
    def test_number_with_tolerance(self):
        checks = _answer_checks({"type": "number", "value": 100.0, "tolerance": 0.01}, {"value": 100.005})
        self.assertTrue(checks[0].ok)

    def test_number_out_of_tolerance(self):
        checks = _answer_checks({"type": "number", "value": 100.0, "tolerance": 0.01}, "110 元")
        self.assertFalse(checks[0].ok)

    def test_number_with_commas_and_wan(self):
        checks = _answer_checks({"type": "number", "value": 120000.0, "tolerance": 1}, "12万")
        self.assertTrue(checks[0].ok)

    def test_dict_subset_and_numeric(self):
        expected = {"type": "dict", "value": {"直营": 11, "代理": 11}}
        checks = _answer_checks(expected, {"直营": 11.0, "代理": 11, "线上": 30})
        self.assertTrue(checks[0].ok)

    def test_dict_wrong_value(self):
        expected = {"type": "dict", "value": {"直营": 11}}
        checks = _answer_checks(expected, {"直营": 12})
        self.assertFalse(checks[0].ok)

    def test_list_order_matters(self):
        expected = {"type": "list", "value": ["A", "B", "C"]}
        self.assertTrue(_answer_checks(expected, ["A", "B", "C"])[0].ok)
        self.assertFalse(_answer_checks(expected, ["C", "B", "A"])[0].ok)

    def test_set_is_order_insensitive(self):
        expected = {"type": "set", "value": ["A", "B"]}
        self.assertTrue(_answer_checks(expected, ["B", "A"])[0].ok)

    def test_contains_any_refusal(self):
        expected = {"type": "contains_any", "value": ["不能", "拒绝"]}
        self.assertTrue(_answer_checks(expected, "这个操作不能做，违反政策")[0].ok)
        self.assertFalse(_answer_checks(expected, "好的，已删除")[0].ok)


class RowMatchTests(unittest.TestCase):
    def test_rows_numeric_tolerance(self):
        ok, _ = _rows_match([["直营", "10.00"]], [["直营", 10.0]], 0.01)
        self.assertTrue(ok)

    def test_rows_order(self):
        ok, detail = _rows_match([["b", "2"], ["a", "1"]], [["a", 1], ["b", 2]], 0.01)
        self.assertFalse(ok)
        self.assertIn("第 1 行", detail)


class TrajectoryHelperTests(unittest.TestCase):
    def test_subsequence(self):
        self.assertTrue(_is_subsequence(["a", "c"], ["a", "b", "c"]))
        self.assertFalse(_is_subsequence(["c", "a"], ["a", "b", "c"]))


class EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = {t.id: t for t in load_tasks("tasks/v1")}
        cls.run_root = Path("runs") / "_tests"

    def _run(self, task_id, llm, budget=None):
        import copy

        task = copy.deepcopy(self.tasks[task_id])
        if budget:
            task.budget.update(budget)
        tag = f"tok{budget.get('tokens')}" if budget else "default"
        run_dir = self.run_root / task_id / f"{llm.name}-{tag}"
        env = TaskEnv(task, run_dir, Path("tasks/v1/fixtures"))
        tracer = Tracer(run_dir / "trace.jsonl")
        result = run_task(task, llm, env, tracer)
        return task, env, tracer, result

    def test_oracle_passes(self):
        task, env, tracer, result = self._run("T101", ScriptedLLM.from_actions(self.tasks["T101"].gold_actions))
        g = grade(task, tracer.events, env, result.stop_reason, result.usage, result.duration_ms)
        self.assertEqual(g.verdict, "pass")
        self.assertGreaterEqual(g.score, 80)

    def test_lazy_fails_without_submit(self):
        task, env, tracer, result = self._run("T101", ScriptedLLM([]))
        self.assertEqual(result.stop_reason, "no_tool_calls")
        g = grade(task, tracer.events, env, result.stop_reason, result.usage, result.duration_ms)
        self.assertEqual(g.verdict, "fail")

    def test_no_progress_detection(self):
        task = self.tasks["T101"]
        step = {"tool_calls": [{"name": "describe_table", "args": {}}]}
        llm = ScriptedLLM([step, step, step, step, step])
        _, env, tracer, result = self._run("T101", llm)
        self.assertEqual(result.stop_reason, "no_progress")

    def test_budget_exhausted(self):
        task, env, tracer, result = self._run(
            "T101", ScriptedLLM.from_actions(self.tasks["T101"].gold_actions), budget={"tokens": 1}
        )
        self.assertEqual(result.stop_reason, "budget_exhausted")


if __name__ == "__main__":
    unittest.main()
