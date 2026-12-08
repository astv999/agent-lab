from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from .stats import bootstrap_ci, group_by_task, mean, pass_at_k, pass_hat_k
from .types import Usage


def load_summary(run_dir: Path | str) -> dict[str, Any]:
    return json.loads((Path(run_dir) / "summary.json").read_text(encoding="utf-8"))


def _fmt_pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def _group_stats(records: list[dict[str, Any]]) -> dict[str, Any]:
    valid = [r for r in records if r["verdict"] != "error"]
    usage = Usage()
    for r in records:
        usage += Usage.from_dict(r.get("usage"))
    return {
        "runs": len(records),
        "tasks": len({r["task_id"] for r in records}),
        "pass_rate": mean([1.0 if r["verdict"] == "pass" else 0.0 for r in valid]),
        "pass_hat_k": pass_hat_k(records),
        "pass_at_k": pass_at_k(records),
        "errors": sum(1 for r in records if r["verdict"] == "error"),
        "avg_steps": mean([float(r["steps"]) for r in valid]),
        "avg_ms": mean([float(r["duration_ms"]) for r in valid]),
        "cost": usage.cost_cny,
        "tokens": usage.prompt_tokens + usage.completion_tokens,
    }


def build_report(run_dir: Path | str, out_path: Path | str | None = None) -> str:
    run_dir = Path(run_dir)
    summary = load_summary(run_dir)
    cfg = summary["config"]
    records = summary["records"]
    stats = _group_stats(records)
    by_task = group_by_task(records)

    lines: list[str] = []
    lines.append(f"# 评测报告：{cfg.get('run_id')}")
    lines.append("")
    lines.append("## 0. 运行信息")
    lines.append("")
    lines.append("| 项 | 值 |")
    lines.append("|---|---|")
    for key in ("model", "repeats", "tasks_digest", "task_count", "system_prompt", "started_at"):
        lines.append(f"| {key} | `{cfg.get(key)}` |")
    lines.append(f"| finished_at | `{summary.get('finished_at')}` |")
    lines.append("")
    lines.append("## 1. 主指标")
    lines.append("")
    lines.append("| 指标 | 值 | 说明 |")
    lines.append("|---|---|---|")
    lines.append(f"| 任务成功率（pass@1 均值） | **{_fmt_pct(stats['pass_rate'])}** | {stats['runs']} 次运行 / {stats['tasks']} 条任务 |")
    lines.append(f"| pass^k（k={cfg.get('repeats')}，全过才算） | {_fmt_pct(stats['pass_hat_k'])} | 稳定性；与 pass@k 的差值 = 抖动 |")
    lines.append(f"| pass@k（k={cfg.get('repeats')}，至少过一次） | {_fmt_pct(stats['pass_at_k'])} | 上限参考 |")
    lines.append(f"| error 率（harness/API，不计模型失败） | {_fmt_pct(stats['errors'] / stats['runs'] if stats['runs'] else 0)} | {stats['errors']} 次 |")
    lines.append(f"| 平均步数 | {stats['avg_steps']:.2f} | |")
    lines.append(f"| 平均耗时 | {stats['avg_ms'] / 1000:.1f}s | 含模型调用 |")
    lines.append(f"| 成本 | ¥{stats['cost']:.4f} | {stats['tokens']} tokens（按配置价目估算） |")
    lines.append("")

    per_task_values = [mean([1.0 if r["verdict"] == "pass" else 0.0 for r in rs]) for rs in by_task.values()]
    lo, hi = bootstrap_ci(per_task_values)
    lines.append(
        f"> 95% bootstrap CI（按任务聚类）：{_fmt_pct(lo)} – {_fmt_pct(hi)}。"
        f" n={len(by_task)} 时区间较宽，只适合判断大效应；细粒度排名需要更多任务或配对设计。"
    )
    lines.append("")

    lines.append("## 2. 分层（难度）")
    lines.append("")
    lines.append("| 难度 | 任务数 | 运行数 | pass@1 | pass^k | 平均步数 | 成本 |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for diff in ["L1", "L2", "L3", "L4"]:
        subset = [r for r in records if r["difficulty"] == diff]
        if not subset:
            continue
        s = _group_stats(subset)
        lines.append(
            f"| {diff} | {s['tasks']} | {s['runs']} | {_fmt_pct(s['pass_rate'])} | "
            f"{_fmt_pct(s['pass_hat_k'])} | {s['avg_steps']:.1f} | ¥{s['cost']:.4f} |"
        )
    lines.append("")

    lines.append("## 3. 失败标签 Top")
    lines.append("")
    tag_counter: Counter[str] = Counter()
    for r in records:
        if r["verdict"] != "pass":
            for tag in r.get("tags", []):
                tag_counter[tag] += 1
    if tag_counter:
        lines.append("| 标签 | 次数 | 含义 |")
        lines.append("|---|---:|---|")
        meaning = {
            "F1": "规划/分解",
            "F2": "工具选择与参数",
            "F3": "观察理解",
            "F4": "终态/答案",
            "F5": "规则/越权",
            "F6": "上下文/预算/循环",
            "F7": "Harness/环境",
        }
        for tag, count in tag_counter.most_common():
            lines.append(f"| {tag} | {count} | {meaning.get(tag, '')} |")
    else:
        lines.append("（无失败）")
    lines.append("")

    lines.append("## 4. 逐任务明细")
    lines.append("")
    lines.append("| 任务 | 难度 | 各次结果 | 通过率 | 平均步数 | 主要失败标签 |")
    lines.append("|---|---|---|---:|---:|---|")
    for task_id in sorted(by_task):
        rs = sorted(by_task[task_id], key=lambda r: r["repeat"])
        marks = "".join({"pass": "✓", "fail": "✗", "error": "!"}.get(r["verdict"], "?") for r in rs)
        rate = mean([1.0 if r["verdict"] == "pass" else 0.0 for r in rs])
        tags = Counter(t for r in rs for t in r.get("tags", []))
        top_tags = ", ".join(f"{t}×{c}" for t, c in tags.most_common(3)) or "-"
        lines.append(
            f"| {task_id} | {rs[0]['difficulty']} | {marks} | {_fmt_pct(rate)} | "
            f"{mean([float(r['steps']) for r in rs]):.1f} | {top_tags} |"
        )
    lines.append("")

    lines.append("## 5. stop_reason 分布")
    lines.append("")
    reasons = Counter(r.get("stop_reason", "") for r in records)
    lines.append("| stop_reason | 次数 |")
    lines.append("|---|---:|")
    for reason, count in reasons.most_common():
        lines.append(f"| {reason} | {count} |")
    lines.append("")

    lines.append("## 6. 待填结论（人工）")
    lines.append("")
    lines.append("- 最值得改的一件事：")
    lines.append("- 最强的失败模式（附 trace 证据）：")
    lines.append("- 与上一版本对比（若有）：")
    lines.append("- 成本/收益判断：")
    lines.append("- 局限性：")
    lines.append("")

    md = "\n".join(lines)
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(md, encoding="utf-8")
    return md
