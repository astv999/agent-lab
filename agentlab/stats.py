from __future__ import annotations

import math
import random
from collections import defaultdict
from typing import Iterable, Sequence


def mean(xs: Sequence[float]) -> float:
    return float(sum(xs) / len(xs)) if xs else 0.0


def group_by_task(records: Iterable[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        out[str(r["task_id"])].append(r)
    return dict(out)


def pass_rates(records: Sequence[dict]) -> dict[str, float]:
    groups = group_by_task(records)
    return {tid: mean([1.0 if r["verdict"] == "pass" else 0.0 for r in rs]) for tid, rs in groups.items()}


def pass_hat_k(records: Sequence[dict]) -> float:
    """Fraction of tasks where ALL repeats pass (reliability, tau-bench style)."""
    groups = group_by_task(records)
    if not groups:
        return 0.0
    ok = sum(1 for rs in groups.values() if all(r["verdict"] == "pass" for r in rs))
    return ok / len(groups)


def pass_at_k(records: Sequence[dict]) -> float:
    """Fraction of tasks where at least one repeat passes."""
    groups = group_by_task(records)
    if not groups:
        return 0.0
    ok = sum(1 for rs in groups.values() if any(r["verdict"] == "pass" for r in rs))
    return ok / len(groups)


def bootstrap_ci(
    per_task_values: Sequence[float],
    n_boot: int = 10_000,
    alpha: float = 0.05,
    seed: int = 7,
) -> tuple[float, float]:
    """Cluster bootstrap over tasks: resample tasks, keep their repeats collapsed."""
    if not per_task_values:
        return (0.0, 0.0)
    rng = random.Random(seed)
    n = len(per_task_values)
    stats = []
    for _ in range(n_boot):
        sample = [per_task_values[rng.randrange(n)] for _ in range(n)]
        stats.append(mean(sample))
    stats.sort()
    lo = stats[int((alpha / 2) * n_boot)]
    hi = stats[min(n_boot - 1, int((1 - alpha / 2) * n_boot))]
    return (lo, hi)


def paired_diff_ci(
    a: dict[str, float],
    b: dict[str, float],
    n_boot: int = 10_000,
    alpha: float = 0.05,
    seed: int = 11,
) -> tuple[float, float, float]:
    """Paired bootstrap for two configs evaluated on the same tasks."""
    keys = sorted(set(a) & set(b))
    if not keys:
        return (0.0, 0.0, 0.0)
    diffs = [a[k] - b[k] for k in keys]
    rng = random.Random(seed)
    stats = []
    for _ in range(n_boot):
        sample = [diffs[rng.randrange(len(diffs))] for _ in diffs]
        stats.append(mean(sample))
    stats.sort()
    lo = stats[int((alpha / 2) * n_boot)]
    hi = stats[min(n_boot - 1, int((1 - alpha / 2) * n_boot))]
    return (mean(diffs), lo, hi)


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value from discordant pair counts."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2**n)
    return min(1.0, 2 * tail)
