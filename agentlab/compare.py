from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .stats import mcnemar_exact, paired_diff_ci, pass_rates
from .report import load_summary


def _task_binary(records: list[dict[str, Any]]) -> dict[str, bool]:
    by_task: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        by_task.setdefault(r["task_id"], []).append(r)
    return {
        tid: sum(1 for r in rs if r["verdict"] == "pass") * 2 >= len(rs)
        for tid, rs in by_task.items()
    }


def compare_runs(run_a: Path | str, run_b: Path | str) -> str:
    a = load_summary(run_a)
    b = load_summary(run_b)
    ra, rb = a["records"], b["records"]
    pa, pb = pass_rates(ra), pass_rates(rb)
    common = sorted(set(pa) & set(pb))
    if not common:
        return "两次运行没有共同任务，无法配对比较。"
    pa = {k: pa[k] for k in common}
    pb = {k: pb[k] for k in common}
    diff, lo, hi = paired_diff_ci(pa, pb)
    ba, bb = _task_binary(ra), _task_binary(rb)
    bcount = sum(1 for k in common if ba.get(k) and not bb.get(k))
    ccount = sum(1 for k in common if bb.get(k) and not ba.get(k))
    p = mcnemar_exact(bcount, ccount)

    lines = [
        f"# 对比：{a['config'].get('run_id')} vs {b['config'].get('run_id')}",
        "",
        f"- 共同任务：{len(common)}",
        f"- A 通过率：{sum(pa.values()) / len(common) * 100:.1f}%",
        f"- B 通过率：{sum(pb.values()) / len(common) * 100:.1f}%",
        f"- 配对差值（A−B）：**{diff * 100:+.1f}pp**，95% bootstrap CI [{lo * 100:+.1f}, {hi * 100:+.1f}]",
        f"- McNemar 精确检验：A 独过 {bcount} 条 / B 独过 {ccount} 条，p={p:.3f}",
        "",
        "| 任务 | A | B | 差值 |",
        "|---|---:|---:|---:|",
    ]
    for k in common:
        lines.append(f"| {k} | {pa[k] * 100:.0f}% | {pb[k] * 100:.0f}% | {(pa[k] - pb[k]) * 100:+.0f}pp |")
    lines += [
        "",
        "> 解读提醒：n 较小时 CI 很宽，`p<0.05` 也只说明“不太像噪声”，不说明改动方向正确；"
        "请结合分层结果与失败标签变化判断。",
    ]
    return "\n".join(lines)
