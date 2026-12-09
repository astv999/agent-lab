from __future__ import annotations

import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .agent import run_task
from .env import TaskEnv
from .graders import grade
from .llm import LLM, LLMError, ScriptedLLM, build_llm
from .prompts import SYSTEM_PROMPT_V1, SYSTEM_PROMPT_V1B, SYSTEM_PROMPT_V2
from .tasks import load_tasks, tasks_digest
from .trace import Tracer
from .types import GradeResult, TaskSpec, Usage

PROMPTS = {"v1": SYSTEM_PROMPT_V1, "v1b": SYSTEM_PROMPT_V1B, "v2": SYSTEM_PROMPT_V2}


@dataclass
class RunConfig:
    tasks_dir: Path = Path("tasks/v1")
    model: str = "mock:oracle"
    repeats: int = 1
    concurrency: int = 4
    run_id: str | None = None
    max_tasks: int | None = None
    resume: bool = False
    keep_env: bool = True
    system_prompt: str = "v1"
    no_cache: bool = False
    max_steps: int | None = None


def _wrong_answer(expected: dict[str, Any] | None) -> Any:
    if not expected:
        return "不知道"
    typ = expected.get("type")
    if typ == "number":
        return float(expected.get("value", 0)) + 999.99
    if typ == "dict":
        return {}
    if typ == "set":
        return []
    if typ == "exact":
        return "错误答案"
    return "不知道"


class Runner:
    def __init__(self, cfg: RunConfig, models_config: Path | str = "configs/models.yaml"):
        self.cfg = cfg
        self.tasks = load_tasks(cfg.tasks_dir)
        if cfg.max_tasks:
            self.tasks = self.tasks[: cfg.max_tasks]
        self.fixtures_root = Path(cfg.tasks_dir) / "fixtures"
        digest = hashlib.sha256(
            f"{tasks_digest(self.tasks)}|{cfg.model}|{cfg.repeats}|{cfg.system_prompt}".encode()
        ).hexdigest()[:6]
        self.run_id = cfg.run_id or f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{digest}"
        self.run_dir = Path("runs") / self.run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._real_llm: LLM | None = None
        self._llm_lock = threading.Lock()

    def _llm_for(self, task: TaskSpec) -> LLM:
        model = self.cfg.model
        if model == "mock:oracle":
            return ScriptedLLM.from_actions(task.gold_actions, name="mock:oracle")
        if model == "mock:lazy":
            return ScriptedLLM([], name="mock:lazy")
        if model == "mock:wrong":
            return ScriptedLLM(
                [{"tool_calls": [{"name": "submit_answer", "args": {"answer": _wrong_answer(task.expected_answer)}}]}],
                name="mock:wrong",
            )
        with self._llm_lock:
            if self._real_llm is None:
                self._real_llm = build_llm(
                    model,
                    config_path="configs/models.yaml",
                    cache_path=Path(".cache") / f"{model}.jsonl",
                    no_cache=self.cfg.no_cache,
                )
        return self._real_llm

    def run(self) -> dict[str, Any]:
        if not self.cfg.model.startswith("mock:"):
            # Fail fast on a missing API key / bad model entry instead of
            # producing 40 error records.
            self._llm_for(self.tasks[0])
        config = asdict(self.cfg)
        config["tasks_dir"] = str(self.cfg.tasks_dir)
        config["run_id"] = self.run_id
        config["task_count"] = len(self.tasks)
        config["tasks_digest"] = tasks_digest(self.tasks)
        config["started_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        (self.run_dir / "config.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        work = [(task, repeat) for task in self.tasks for repeat in range(self.cfg.repeats)]
        records: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=max(1, self.cfg.concurrency)) as pool:
            for record in pool.map(self._one, work):
                records.append(record)
                mark = {"pass": "PASS", "fail": "FAIL", "error": "ERR "}.get(record["verdict"], "?")
                print(f"[{mark}] {record['task_id']} r{record['repeat']} score={record['score']:.1f} "
                      f"steps={record['steps']} {record.get('stop_reason', '')}", flush=True)

        summary = {
            "config": config,
            "records": records,
            "finished_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        (self.run_dir / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return summary

    def _one(self, item: tuple[TaskSpec, int]) -> dict[str, Any]:
        task, repeat = item
        run_dir = self.run_dir / task.id / f"r{repeat}"
        grade_path = run_dir / "grade.json"
        if self.cfg.resume and grade_path.exists():
            saved = json.loads(grade_path.read_text(encoding="utf-8"))
            return saved

        run_dir.mkdir(parents=True, exist_ok=True)
        tracer: Tracer | None = None
        try:
            env = TaskEnv(task, run_dir, self.fixtures_root)
            tracer = Tracer(run_dir / "trace.jsonl")
            llm = self._llm_for(task)
            system_prompt = PROMPTS.get(self.cfg.system_prompt, SYSTEM_PROMPT_V1)
            agent_result = run_task(task, llm, env, tracer, system_prompt=system_prompt)
            result = grade(
                task=task,
                events=tracer.events,
                env=env,
                stop_reason=agent_result.stop_reason,
                usage=agent_result.usage,
                duration_ms=agent_result.duration_ms,
            )
        except Exception as exc:  # noqa: BLE001
            result = GradeResult(
                task_id=task.id,
                verdict="error",
                score=0.0,
                hard_fail=True,
                fail_tags=["F7"],
                stop_reason="harness_error",
                error=f"{type(exc).__name__}: {exc}",
            )
        record = {
            "task_id": task.id,
            "difficulty": task.difficulty,
            "repeat": repeat,
            "verdict": result.verdict,
            "score": round(result.score, 2),
            "hard_fail": result.hard_fail,
            "tags": result.fail_tags,
            "stop_reason": result.stop_reason,
            "steps": result.steps,
            "usage": result.usage.to_dict(),
            "duration_ms": result.duration_ms,
            "error": result.error,
            "checks": [c.to_dict() for c in result.checks],
        }
        grade_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        return record


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    from .stats import group_by_task, mean, pass_at_k, pass_hat_k

    valid = [r for r in records if r["verdict"] != "error"]
    errors = len(records) - len(valid)
    groups = group_by_task(records)
    usage = Usage()
    for r in records:
        usage += Usage.from_dict(r.get("usage"))
    return {
        "runs": len(records),
        "tasks": len(groups),
        "errors": errors,
        "error_rate": errors / len(records) if records else 0.0,
        "pass_at_1": mean([1.0 if r["verdict"] == "pass" else 0.0 for r in valid]),
        "pass_hat_k": pass_hat_k(records),
        "pass_at_k": pass_at_k(records),
        "avg_steps": mean([float(r["steps"]) for r in valid]),
        "avg_duration_ms": mean([float(r["duration_ms"]) for r in valid]),
        "cost_cny": usage.cost_cny,
        "tokens": usage.prompt_tokens + usage.completion_tokens,
    }
