from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import yaml

from .types import TaskSpec

KNOWN_DIFFICULTIES = {"L1", "L2", "L3", "L4"}
REQUIRED_TOOLS = {
    "list_files",
    "read_file",
    "write_file",
    "describe_table",
    "sql_query",
    "sql_exec",
    "export_csv",
    "calc",
    "search_text",
    "ask_user",
    "submit_answer",
}


class TaskLoadError(ValueError):
    pass


def load_task(path: Path | str) -> TaskSpec:
    p = Path(path)
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TaskLoadError(f"{p}: YAML 顶层必须是对象")
    try:
        task = TaskSpec.from_dict(data)
    except Exception as exc:  # noqa: BLE001
        raise TaskLoadError(f"{p}: {exc}") from exc
    if task.difficulty not in KNOWN_DIFFICULTIES:
        raise TaskLoadError(f"{p}: difficulty 必须是 {sorted(KNOWN_DIFFICULTIES)}")
    unknown = set(task.allowed_tools) - REQUIRED_TOOLS
    if unknown:
        raise TaskLoadError(f"{p}: allowed_tools 含未知工具 {sorted(unknown)}")
    if not task.allowed_tools:
        raise TaskLoadError(f"{p}: allowed_tools 不能为空")
    if "submit_answer" not in task.allowed_tools:
        raise TaskLoadError(f"{p}: allowed_tools 必须包含 submit_answer")
    gold_tools = {str(a.get("tool")) for a in task.gold_actions}
    unknown_gold = gold_tools - set(task.allowed_tools)
    if unknown_gold:
        raise TaskLoadError(f"{p}: gold_actions 使用了 allowed_tools 之外的工具 {sorted(unknown_gold)}")
    required_tools = {str(name) for name in (task.trajectory or {}).get("required_tools", [])}
    unknown_required = required_tools - set(task.allowed_tools)
    if unknown_required:
        raise TaskLoadError(
            f"{p}: trajectory.required_tools 使用了 allowed_tools 之外的工具 {sorted(unknown_required)}"
        )
    if not task.gold_actions:
        raise TaskLoadError(f"{p}: 缺少 gold_actions（oracle 回放）")
    if task.gold_actions[-1].get("tool") != "submit_answer":
        raise TaskLoadError(f"{p}: gold_actions 最后一步必须是 submit_answer")
    if not task.expected_answer and not task.expected_state:
        raise TaskLoadError(f"{p}: 至少要有一条 expected_answer 或 expected_state 断言")
    return task


def load_tasks(tasks_dir: Path | str) -> list[TaskSpec]:
    d = Path(tasks_dir)
    if not d.is_dir():
        raise TaskLoadError(f"任务目录不存在: {d}")
    files = sorted(d.glob("T*.yaml")) + sorted(d.glob("T*.yml"))
    if not files:
        raise TaskLoadError(f"{d} 下没有 T*.yaml")
    tasks = [load_task(f) for f in files]
    ids = [t.id for t in tasks]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        raise TaskLoadError(f"任务 id 重复: {sorted(dup)}")
    return sorted(tasks, key=lambda t: t.id)


def tasks_digest(tasks: list[TaskSpec]) -> str:
    h = hashlib.sha256()
    for t in sorted(tasks, key=lambda x: x.id):
        h.update(t.id.encode("utf-8"))
        h.update(str(t.to_dict()).encode("utf-8"))
    return h.hexdigest()[:16]
