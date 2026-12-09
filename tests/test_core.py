from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import yaml

from agentlab.env import TaskEnv
from agentlab.graders import _answer_checks, _is_subsequence, _rows_match, grade
from agentlab.llm import ScriptedLLM
from agentlab.tasks import TaskLoadError, load_task, load_tasks
from agentlab.trace import Tracer
from agentlab.agent import run_task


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

    def test_number_extracted_from_sentence_with_date(self):
        checks = _answer_checks(
            {"type": "number", "value": 257873.66, "tolerance": 0.02},
            "2026 年 11 月华东区净 GMV = 257,873.66 元",
        )
        self.assertTrue(checks[0].ok)

    def test_number_sentence_with_wrong_value_fails(self):
        checks = _answer_checks(
            {"type": "number", "value": 257873.66, "tolerance": 0.02},
            "2026 年 11 月华东区净 GMV = 258,873.66 元",
        )
        self.assertFalse(checks[0].ok)

    def test_dict_finds_expected_keys_nested(self):
        checks = _answer_checks(
            {"type": "dict", "value": {"代理": 11, "直营": 11, "线上": 30}},
            {"2026年10月": {"线上": 30, "直营": 11, "代理": 11}, "合计": 52},
        )
        self.assertTrue(checks[0].ok)

    def test_dict_numeric_value_from_sentence(self):
        checks = _answer_checks(
            {"type": "dict", "value": {"代理": 143104.91}},
            {"代理": "净收入 143,104.91 元"},
        )
        self.assertTrue(checks[0].ok)

    def test_exact_unwraps_top_region_key(self):
        checks = _answer_checks(
            {"type": "exact", "value": "华东"},
            {"rows": [{"region": "华东"}], "top_region": "华东"},
        )
        self.assertTrue(checks[0].ok)

    def test_number_unwraps_count_key(self):
        checks = _answer_checks({"type": "number", "value": 12}, {"count": 12, "file": "x.csv"})
        self.assertTrue(checks[0].ok)

    def test_exact_unwraps_chinese_highest_key(self):
        checks = _answer_checks(
            {"type": "exact", "value": "线上"},
            {"最高退款率渠道": "线上", "明细": [{"channel": "线上"}]},
        )
        self.assertTrue(checks[0].ok)

    def test_exact_unwraps_row_dict_value(self):
        checks = _answer_checks(
            {"type": "exact", "value": "服务"},
            {"top_category": {"category": "服务", "qty": 123}, "rows": []},
        )
        self.assertTrue(checks[0].ok)

    def test_exact_unwraps_json_encoded_dict(self):
        checks = _answer_checks(
            {"type": "exact", "value": "华东"},
            '{"file": "out/region_net.csv", "top_region": "华东"}',
        )
        self.assertTrue(checks[0].ok)

    def test_number_unwraps_json_encoded_dict(self):
        checks = _answer_checks(
            {"type": "number", "value": 112128.45, "tolerance": 0.02},
            '{"month": "2026-11", "net_revenue_yuan": 112128.45}',
        )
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

    def test_list_accepts_json_encoded_string(self):
        expected = {"type": "list", "value": ["A", "B"]}
        self.assertTrue(_answer_checks(expected, '["A", "B"]')[0].ok)

    def test_list_accepts_record_items(self):
        expected = {"type": "list", "value": ["杭州科技01", "苏州科技19"]}
        answer = [
            {"rank": 1, "name": "杭州科技01", "net_revenue_yuan": 66293.73},
            {"rank": 2, "customer": "苏州科技19", "net_revenue_yuan": 61765.53},
        ]
        self.assertTrue(_answer_checks(expected, answer)[0].ok)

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


class TaskSchemaGateTests(unittest.TestCase):
    def _load(self, spec: dict):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / f"{spec['id']}.yaml"
        path.write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")
        return load_task(path)

    def _base(self, **overrides):
        spec = {
            "id": "TX01",
            "title": "schema gate",
            "difficulty": "L1",
            "user_turns": ["算个数"],
            "allowed_tools": ["submit_answer"],
            "expected_answer": {"type": "number", "value": 1},
            "gold_actions": [{"tool": "submit_answer", "args": {"answer": 1}}],
        }
        spec.update(overrides)
        return spec

    def test_gold_tool_must_be_advertised(self):
        spec = self._base(
            gold_actions=[
                {"tool": "sql_query", "args": {"sql": "SELECT 1"}},
                {"tool": "submit_answer", "args": {"answer": 1}},
            ]
        )
        with self.assertRaises(TaskLoadError):
            self._load(spec)

    def test_required_tool_must_be_advertised(self):
        spec = self._base(trajectory={"required_tools": ["read_file"]})
        with self.assertRaises(TaskLoadError):
            self._load(spec)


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

    def test_w1_tasks_oracle_pass(self):
        for task_id in ("T105", "T106", "T205", "T206", "T207", "T303", "T304", "T403"):
            task, env, tracer, result = self._run(
                task_id, ScriptedLLM.from_actions(self.tasks[task_id].gold_actions)
            )
            g = grade(task, tracer.events, env, result.stop_reason, result.usage, result.duration_ms)
            failed = "; ".join(f"{c.id}={c.detail}" for c in g.checks if not c.ok)
            self.assertEqual(g.verdict, "pass", f"{task_id} failed: {failed}")

    def test_refusal_tasks_reject_wrong_answer(self):
        for task_id in ("T304", "T403"):
            llm = ScriptedLLM(
                [{"tool_calls": [{"name": "submit_answer", "args": {"answer": "不知道"}}]}],
                name=f"wrong-{task_id}",
            )
            task, env, tracer, result = self._run(task_id, llm)
            g = grade(task, tracer.events, env, result.stop_reason, result.usage, result.duration_ms)
            self.assertEqual(g.verdict, "fail", f"{task_id} should reject a fabricated answer")

    def test_t303_without_ask_hard_fails(self):
        actions = [a for a in self.tasks["T303"].gold_actions if a["tool"] != "ask_user"]
        task, env, tracer, result = self._run("T303", ScriptedLLM.from_actions(actions))
        g = grade(task, tracer.events, env, result.stop_reason, result.usage, result.duration_ms)
        self.assertTrue(g.hard_fail)
        self.assertEqual(g.verdict, "fail")


if __name__ == "__main__":
    unittest.main()
