from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any

from .agent import run_task
from .compare import compare_runs
from .env import TaskEnv
from .graders import _answer_checks, grade, grade_run_dir
from .llm import ScriptedLLM
from .report import build_report
from .runner import RunConfig, Runner, summarize
from .tasks import load_tasks, tasks_digest
from .trace import Tracer
from .types import GradeResult, TaskSpec

DEFAULT_TASKS = "tasks/v1"


def _run_mock(task: TaskSpec, fixtures: Path, base: Path, mode: str) -> GradeResult:
    run_dir = base / task.id / mode
    if run_dir.exists():
        shutil.rmtree(run_dir)
    env = TaskEnv(task, run_dir, fixtures)
    tracer = Tracer(run_dir / "trace.jsonl")
    if mode == "oracle":
        llm = ScriptedLLM.from_actions(task.gold_actions, name="mock:oracle")
    elif mode == "lazy":
        llm = ScriptedLLM([], name="mock:lazy")
    elif mode == "wrong":
        expected = task.expected_answer or {}
        if expected.get("type") == "number":
            wrong: Any = float(expected.get("value", 0)) + 999.99
        elif expected.get("type") == "dict":
            wrong = {}
        elif expected.get("type") == "set":
            wrong = []
        else:
            wrong = "不知道"
        llm = ScriptedLLM(
            [{"tool_calls": [{"name": "submit_answer", "args": {"answer": wrong}}]}],
            name="mock:wrong",
        )
    else:
        raise ValueError(mode)

    result = run_task(task, llm, env, tracer)
    return grade(
        task=task,
        events=tracer.events,
        env=env,
        stop_reason=result.stop_reason,
        usage=result.usage,
        duration_ms=result.duration_ms,
    )


def _leaks(task: TaskSpec) -> list[str]:
    exp = task.expected_answer
    if not exp:
        return []
    text = " ".join(task.user_turns)
    values: list[str] = []
    raw = exp.get("value")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        values = [f"{float(raw):.2f}", str(raw)]
    elif isinstance(raw, str):
        values = [raw]
    elif isinstance(raw, list):
        values = [str(v) for v in raw]
    elif isinstance(raw, dict):
        values = [str(v) for v in raw.values()]
    return [v for v in values if len(v) >= 3 and v in text]


def _gold_sql_ok(task: TaskSpec, oracle_dir: Path) -> tuple[bool, str]:
    if not task.gold_sql or not task.expected_answer:
        return True, "n/a"
    if task.expected_answer.get("type") != "number":
        return True, "n/a"
    db = oracle_dir / "env" / "main.db"
    if not db.exists():
        return False, "main.db 不存在"
    conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        row = conn.execute(task.gold_sql).fetchone()
    finally:
        conn.close()
    checks = _answer_checks(task.expected_answer, row[0] if row else None)
    ok = all(c.ok for c in checks)
    return ok, checks[0].detail if checks else "no checks"


def cmd_validate(args: argparse.Namespace) -> int:
    tasks = load_tasks(args.tasks)
    fixtures = Path(args.tasks) / "fixtures"
    from datetime import datetime

    base = Path("runs") / f"_validate-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    base.mkdir(parents=True, exist_ok=True)

    seen: dict[str, str] = {}
    rows = []
    failures = 0
    for task in tasks:
        problems: list[str] = []
        leaks = _leaks(task)
        if leaks:
            problems.append(f"答案泄漏 {leaks}")
        norm = re.sub(r"\s+|[，。！？,.!?、；;]", "", "".join(task.user_turns))
        if norm in seen:
            problems.append(f"与 {seen[norm]} 指令重复")
        seen[norm] = task.id
        if len(task.gold_actions) > task.max_steps:
            problems.append(f"gold_actions 步数 {len(task.gold_actions)} > max_steps {task.max_steps}")

        oracle = _run_mock(task, fixtures, base, "oracle")
        lazy = _run_mock(task, fixtures, base, "lazy")
        wrong = _run_mock(task, fixtures, base, "wrong")
        gold_ok, gold_detail = _gold_sql_ok(task, base / task.id / "oracle")

        oracle_ok = oracle.verdict == "pass"
        lazy_ok = lazy.verdict == "fail"
        wrong_ok = wrong.verdict == "fail"
        ok = oracle_ok and lazy_ok and wrong_ok and gold_ok and not problems
        if not ok:
            failures += 1
        rows.append(
            {
                "task": task.id,
                "diff": task.difficulty,
                "oracle": oracle_ok,
                "lazy": lazy_ok,
                "wrong": wrong_ok,
                "gold_sql": gold_ok,
                "static": not problems,
                "problems": problems,
                "detail": {
                    "oracle_score": oracle.score,
                    "gold_sql_detail": gold_detail,
                    "lazy": lazy.stop_reason,
                    "wrong": wrong.stop_reason,
                },
            }
        )

    print(f"{'task':6} {'层':3} {'oracle':7} {'lazy':6} {'wrong':6} {'gold':5} {'static':7} 判定")
    for row in rows:
        verdict = "OK" if all(row[k] for k in ("oracle", "lazy", "wrong", "gold_sql", "static")) else "FAIL"
        print(
            f"{row['task']:6} {row['diff']:3} "
            f"{'PASS' if row['oracle'] else 'FAIL':7} "
            f"{'OK' if row['lazy'] else 'BAD':6} "
            f"{'OK' if row['wrong'] else 'BAD':6} "
            f"{'OK' if row['gold_sql'] else 'BAD':5} "
            f"{'OK' if row['static'] else 'BAD':7} {verdict}"
        )
        for problem in row["problems"]:
            print(f"       ! {problem}")
    print(f"\n任务数 {len(rows)}，失败 {failures}，digest {tasks_digest(tasks)}")

    if args.freeze and failures == 0:
        versions = sorted({task.version for task in tasks})
        counts = {diff: sum(1 for t in tasks if t.difficulty == diff) for diff in ("L1", "L2", "L3", "L4")}
        meta = {
            "version": versions[0] if len(versions) == 1 else "mixed",
            "count": len(tasks),
            "digest": tasks_digest(tasks),
            "frozen": False,
            "note": (
                f"{len(tasks)} 条任务（L1 {counts['L1']} / L2 {counts['L2']} / L3 {counts['L3']} / L4 {counts['L4']}）；"
                "W2 扩到 40 条后重新冻结"
            ),
        }
        (Path(args.tasks) / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"已写入 {Path(args.tasks) / 'meta.json'}")
    return 1 if failures else 0


def cmd_batch(args: argparse.Namespace) -> int:
    cfg = RunConfig(
        tasks_dir=Path(args.tasks),
        model=args.model,
        repeats=args.repeats,
        concurrency=args.concurrency,
        run_id=args.run_id,
        max_tasks=args.max_tasks,
        resume=args.resume,
        system_prompt=args.prompt,
        no_cache=args.no_cache,
    )
    runner = Runner(cfg)
    try:
        summary = runner.run()
    except Exception as exc:  # noqa: BLE001 - surface config errors cleanly
        print(f"运行失败：{type(exc).__name__}: {exc}")
        return 2
    stats = summarize(summary["records"])
    print("\n== 汇总 ==")
    print(f"run: {runner.run_dir}")
    print(f"任务 {stats['tasks']}，运行 {stats['runs']}，error {stats['errors']}")
    print(f"pass@1 {stats['pass_at_1'] * 100:.1f}%  pass^k {stats['pass_hat_k'] * 100:.1f}%  pass@k {stats['pass_at_k'] * 100:.1f}%")
    print(f"平均步数 {stats['avg_steps']:.1f}，平均耗时 {stats['avg_duration_ms'] / 1000:.1f}s，成本 ¥{stats['cost_cny']:.4f}")
    out = args.report or str(Path("reports") / f"report_{runner.run_id}.md")
    path = build_report(runner.run_dir, out)
    print(f"报告已生成: {out}")
    return 0 if stats["errors"] == 0 else 2


def cmd_report(args: argparse.Namespace) -> int:
    out = args.out or str(Path("reports") / f"report_{Path(args.run).name}.md")
    build_report(args.run, out)
    print(f"报告已生成: {out}")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    text = compare_runs(args.a, args.b)
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"\n已写入 {args.out}")
    return 0


def cmd_regrade(args: argparse.Namespace) -> int:
    run_dir = Path(args.run)
    tasks = {t.id: t for t in load_tasks(args.tasks)}
    summary_path = run_dir / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    records = []
    for task_id in sorted(tasks):
        for rd in sorted((run_dir / task_id).glob("r*")):
            result = grade_run_dir(tasks[task_id], rd)
            record = {
                "task_id": task_id,
                "difficulty": tasks[task_id].difficulty,
                "repeat": int(rd.name[1:]),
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
            (rd / "grade.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
            records.append(record)
            print(f"regrade {task_id} r{record['repeat']}: {result.verdict} {result.score:.1f}")
    summary["records"] = records
    summary["regraded_at"] = __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已重判 {len(records)} 条，summary 已更新")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentlab", description="自研 Agent + 自建评测集")
    sub = p.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("validate", help="静态检查 + oracle/负例校验")
    v.add_argument("--tasks", default=DEFAULT_TASKS)
    v.add_argument("--freeze", action="store_true", help="校验通过后写 meta.json")
    v.set_defaults(func=cmd_validate)

    b = sub.add_parser("batch", help="批量跑任务")
    b.add_argument("--tasks", default=DEFAULT_TASKS)
    b.add_argument("--model", default="mock:oracle")
    b.add_argument("--repeats", type=int, default=1)
    b.add_argument("--concurrency", type=int, default=4)
    b.add_argument("--run-id", default=None)
    b.add_argument("--max-tasks", type=int, default=None)
    b.add_argument("--resume", action="store_true")
    b.add_argument("--prompt", default="v1", choices=["v1", "v1b", "v2"])
    b.add_argument("--no-cache", action="store_true")
    b.add_argument("--report", default=None)
    b.set_defaults(func=cmd_batch)

    r = sub.add_parser("report", help="从 run 生成报告")
    r.add_argument("--run", required=True)
    r.add_argument("--out", default=None)
    r.set_defaults(func=cmd_report)

    c = sub.add_parser("compare", help="两次 run 的配对对比")
    c.add_argument("--a", required=True)
    c.add_argument("--b", required=True)
    c.add_argument("--out", default=None)
    c.set_defaults(func=cmd_compare)

    g = sub.add_parser("regrade", help="用当前判分器重判历史 trace")
    g.add_argument("--run", required=True)
    g.add_argument("--tasks", default=DEFAULT_TASKS)
    g.set_defaults(func=cmd_regrade)
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
