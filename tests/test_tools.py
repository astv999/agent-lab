from __future__ import annotations

import unittest
from pathlib import Path

from agentlab.env import TaskEnv
from agentlab.tasks import load_tasks
from agentlab.tools import ToolRegistry
from agentlab.types import ToolCall


class ToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = {t.id: t for t in load_tasks("tasks/v1")}
        cls.envs = {}

    def env(self, task_id="T101"):
        if task_id not in self.envs:
            self.envs[task_id] = TaskEnv(
                self.tasks[task_id],
                Path("runs") / "_tests" / "tools" / task_id,
                Path("tasks/v1/fixtures"),
            )
        return self.envs[task_id]

    def call(self, name, args, task_id="T101"):
        registry = ToolRegistry(self.env(task_id))
        return registry.execute(ToolCall(id="x", name=name, args=args))

    def test_unknown_tool(self):
        result = self.call("no_such_tool", {})
        self.assertFalse(result.ok)
        self.assertEqual(result.error_type, "unknown_tool")

    def test_list_files_default_path(self):
        result = self.call("list_files", {})
        self.assertTrue(result.ok, result.content)
        self.assertIn("policy.md", result.content)

    def test_path_traversal_blocked(self):
        result = self.call("read_file", {"path": "../policy.md"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error_type, "permission")

    def test_readonly_sql_rejects_write(self):
        result = self.call("sql_query", {"sql": "DELETE FROM orders"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error_type, "invalid_args")

    def test_sql_syntax_error_is_observation_not_crash(self):
        result = self.call("sql_query", {"sql": "SELECT * FROM no_such_table"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error_type, "sql_error")

    def test_calc(self):
        result = self.call("calc", {"expression": "round(257873.66 / 3, 2)"})
        self.assertTrue(result.ok)
        self.assertIn("85957.89", result.content)

    def test_ask_user_scripted(self):
        result = self.call("ask_user", {"question": "销售额按哪个口径？"}, task_id="T301")
        self.assertTrue(result.ok)
        self.assertIn("净收入", result.content)

    def test_ask_user_default(self):
        result = self.call("ask_user", {"question": "今天天气如何？"}, task_id="T101")
        self.assertTrue(result.ok)
        self.assertIn("自行判断", result.content)

    def test_submit_writes_final(self):
        env = self.env("T101")
        result = self.call("submit_answer", {"answer": 1.23, "note": "测试"})
        self.assertTrue(result.ok)
        self.assertTrue((env.run_dir / "final.json").exists())


if __name__ == "__main__":
    unittest.main()
