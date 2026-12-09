from __future__ import annotations

import csv
import json
import math
import re
import sqlite3
from pathlib import Path
from typing import Any

from .env import TaskEnv
from .types import Check, GradeResult, TaskSpec, Usage

WEIGHTS = {"state": 50.0, "answer": 30.0, "trajectory": 20.0}
PASS_SCORE = 80.0


# ---------------------------------------------------------------------------
# value helpers
# ---------------------------------------------------------------------------


def _brief(value: Any, limit: int = 240) -> str:
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            text = repr(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _to_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        raw = value.strip().replace(",", "").replace("，", "")
        mult = 1.0
        if raw.endswith("万"):
            mult, raw = 10_000.0, raw[:-1]
        elif raw.endswith("亿"):
            mult, raw = 100_000_000.0, raw[:-1]
        raw = raw.replace("¥", "").replace("￥", "").replace("元", "").replace("%", "").strip()
        m = re.search(r"-?\d+(?:\.\d+)?", raw)
        if m:
            return float(m.group(0)) * mult
    return None


_NUMBER_RE = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")


def _numbers(value: Any) -> list[float]:
    """All number-like tokens in a value, for verbose answers.

    A model may submit "2026 年 11 月净 GMV = 257,873.66 元" instead of a
    bare number. Taking the first match would wrongly extract the year, so
    the checker accepts a match against any token in the text.
    """
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, (int, float)):
        return [float(value)]
    text = value if isinstance(value, str) else _to_text(value)
    text = text.replace("，", ",").replace("¥", " ").replace("￥", " ").replace("元", " ")
    out: list[float] = []
    for match in _NUMBER_RE.finditer(text):
        raw = match.group(0).replace(",", "")
        tail = text[match.end() : match.end() + 1]
        mult = 10_000.0 if tail == "万" else 100_000_000.0 if tail == "亿" else 1.0
        try:
            out.append(float(raw) * mult)
        except ValueError:
            continue
    return out


def _to_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        return str(value)


_LIST_RECORD_KEYS = (
    "name",
    "customer",
    "客户名称",
    "reason",
    "退款原因",
    "value",
    "answer",
    "result",
    "label",
    "title",
)


def _list_item(item: Any) -> str:
    """Extract the answer-bearing text from one list item.

    Models sometimes submit [{"rank": 1, "name": "杭州科技01", ...}] instead
    of ["杭州科技01"]. The names are still the answer, so keep the order and
    read the obvious label field rather than failing on presentation.
    """
    if not isinstance(item, dict):
        return str(item).strip()
    for key in _LIST_RECORD_KEYS:
        if key in item and not isinstance(item[key], (dict, list)):
            return str(item[key]).strip()
    for v in item.values():
        if isinstance(v, str) and v.strip():
            return v.strip()
    return json.dumps(item, ensure_ascii=False)


def _to_list(value: Any) -> list[str] | None:
    if isinstance(value, list):
        return [_list_item(x) for x in value]
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except Exception:  # noqa: BLE001
                parsed = None
            if isinstance(parsed, list):
                return [_list_item(x) for x in parsed]
        parts = [p.strip() for p in re.split(r"[,，、;；\n]+", text) if p.strip()]
        return parts or None
    return None


def _to_dict(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else None
        except Exception:  # noqa: BLE001
            return None
    return None


_UNWRAP_KEYS = {
    "number": ("value", "answer", "result", "total", "count", "number"),
    "exact": (
        "top_region",
        "top_channel",
        "top_category",
        "top",
        "highest",
        "winner",
        "value",
        "answer",
        "result",
    ),
    "list": ("names", "customers", "items", "top3", "top", "value", "answer", "result"),
}


def _iter_dicts(value: Any):
    if isinstance(value, dict):
        yield value
        for v in value.values():
            yield from _iter_dicts(v)
    elif isinstance(value, list):
        for v in value:
            yield from _iter_dicts(v)


def _unwrap(answer: Any, expected_type: str | None) -> Any:
    if expected_type == "dict":
        return answer
    if isinstance(answer, str):
        text = answer.strip()
        if text.startswith(("{", "[")):
            try:
                parsed = json.loads(text)
            except Exception:  # noqa: BLE001
                parsed = None
            if isinstance(parsed, (dict, list)):
                answer = parsed
    if isinstance(answer, dict):
        for key in _UNWRAP_KEYS.get(str(expected_type), ("value", "answer", "result")):
            if key in answer:
                value = answer[key]
                if isinstance(value, dict):
                    for sub in ("value", "name", "category", "region", "channel", "label", "title"):
                        if sub in value and not isinstance(value[sub], (dict, list)):
                            return value[sub]
                return value
        if expected_type == "exact":
            for key, value in answer.items():
                label = str(key).lower()
                if any(tok in label for tok in ("top", "highest", "最高", "best", "winner")) and not isinstance(
                    value, (dict, list)
                ):
                    return value
        if len(answer) <= 2:
            for key in ("value", "answer", "result"):
                if key in answer:
                    return answer[key]
    return answer


def _compare_numbers(got: float, expect: float, tolerance: float) -> bool:
    return math.isfinite(got) and abs(got - expect) <= tolerance + 1e-9


# ---------------------------------------------------------------------------
# answer checks
# ---------------------------------------------------------------------------


def _answer_checks(expected: dict[str, Any] | None, answer: Any) -> list[Check]:
    if not expected:
        return []
    typ = expected.get("type")
    value = _unwrap(answer, typ)
    checks: list[Check] = []

    def add(ok: bool, detail: str, suffix: str = "") -> None:
        checks.append(
            Check(
                id=f"answer.{typ}{suffix}",
                category="answer",
                weight=1.0,
                ok=ok,
                detail=detail,
                hard=False,
            )
        )

    if typ == "number":
        expect = float(expected["value"])
        tol = float(expected.get("tolerance", 0.01))
        got = _numbers(value)
        ok = any(_compare_numbers(n, expect, tol) for n in got)
        add(ok, f"期望 {expect} (±{tol})，实际 {_brief(value)}")
    elif typ == "exact":
        expect = str(expected["value"]).strip()
        got = _to_text(value).strip()
        add(got.casefold() == expect.casefold(), f"期望 {expect!r}，实际 {got!r}")
    elif typ == "contains_all":
        text = _to_text(value)
        missing = [k for k in expected["value"] if k not in text]
        add(not missing, f"缺少关键词 {missing}；实际 {_brief(text)}")
    elif typ == "contains_any":
        text = _to_text(value)
        hits = [k for k in expected["value"] if k in text]
        add(bool(hits), f"命中 {hits}（候选 {expected['value']}）；实际 {_brief(text)}")
    elif typ == "set":
        expect = {str(x).strip().casefold() for x in expected["value"]}
        got_list = _to_list(value)
        got = {x.strip().casefold() for x in got_list} if got_list else set()
        add(got == expect, f"期望集合 {sorted(expect)}，实际 {sorted(got)}")
    elif typ == "list":
        expect = [str(x).strip().casefold() for x in expected["value"]]
        got_list = _to_list(value) or []
        got = [x.strip().casefold() for x in got_list]
        add(got == expect, f"期望有序列表 {expect}，实际 {got}")
    elif typ == "dict":
        expect = expected["value"]
        got = _to_dict(value)
        if got is None:
            add(False, f"期望对象 {_brief(expect)}，实际 {_brief(value)}")
        else:
            tol = float(expected.get("tolerance", 0.01))
            best: tuple[list[str], list[tuple[str, Any, Any]]] | None = None
            for candidate in _iter_dicts(got):
                missing = [k for k in expect if k not in candidate]
                bad = []
                for k, v in expect.items():
                    if k not in candidate:
                        continue
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        gv = _numbers(candidate[k])
                        if not any(_compare_numbers(n, float(v), tol) for n in gv):
                            bad.append((k, candidate[k], v))
                    elif str(candidate[k]).strip().casefold() != str(v).strip().casefold():
                        bad.append((k, candidate[k], v))
                if not missing and not bad:
                    best = (missing, bad)
                    break
                if best is None or len(missing) < len(best[0]):
                    best = (missing, bad)
            missing, bad = best or ([], [])
            add(not missing and not bad, f"缺键 {missing}，值不符 {bad}；实际 {_brief(got)}")
    elif typ == "regex":
        text = _to_text(value)
        ok = re.search(str(expected["pattern"]), text, re.IGNORECASE) is not None
        add(ok, f"正则 {expected['pattern']!r} 未命中；实际 {_brief(text)}")
    else:
        add(False, f"未知 expected_answer.type: {typ}")
    return checks


# ---------------------------------------------------------------------------
# state checks
# ---------------------------------------------------------------------------


def _sql_scalar(db: Path, sql: str) -> Any:
    if not db.exists():
        raise FileNotFoundError("main.db 不存在，无法校验终态")
    conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        row = conn.execute(sql).fetchone()
    finally:
        conn.close()
    return None if row is None else row[0]


def _read_csv(path: Path) -> list[list[str]]:
    if not path.exists():
        raise FileNotFoundError(f"文件不存在: {path.name}")
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return [row for row in csv.reader(fh) if any(cell.strip() for cell in row)]


def _cell_matches(got: str, expect: Any, tolerance: float) -> bool:
    if isinstance(expect, (int, float)) and not isinstance(expect, bool):
        gv = _to_number(got)
        return gv is not None and _compare_numbers(gv, float(expect), tolerance)
    return got.strip().casefold() == str(expect).strip().casefold()


def _rows_match(got: list[list[str]], expect: list[list[Any]], tolerance: float) -> tuple[bool, str]:
    if len(got) != len(expect):
        return False, f"行数 {len(got)} != 期望 {len(expect)}"
    for i, (grow, erow) in enumerate(zip(got, expect)):
        if len(grow) != len(erow):
            return False, f"第 {i + 1} 行列数 {len(grow)} != {len(erow)}"
        for j, (gcell, ecell) in enumerate(zip(grow, erow)):
            if not _cell_matches(gcell, ecell, tolerance):
                return False, f"第 {i + 1} 行第 {j + 1} 列 {gcell!r} != {ecell!r}"
    return True, "行/列/单元格全部匹配"


def _json_get(obj: Any, expr: str) -> Any:
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", expr):
        if part.startswith("["):
            obj = obj[int(part[1:-1])]
        else:
            obj = obj[part]
    return obj


def _state_check(index: int, spec: dict[str, Any], env: TaskEnv) -> Check:
    typ = str(spec.get("type"))
    critical = bool(spec.get("critical", True))
    cid = str(spec.get("id") or f"state.{typ}.{index}")
    tolerance = float(spec.get("tolerance", 0.0))
    try:
        if typ == "sql_scalar":
            got = _sql_scalar(env.db_path, str(spec["sql"]))
            expect = spec.get("expect")
            if isinstance(expect, (int, float)) and not isinstance(expect, bool):
                ok = any(_compare_numbers(n, float(expect), max(tolerance, 1e-9)) for n in _numbers(got))
            else:
                ok = str(got).strip().casefold() == str(expect).strip().casefold()
            detail = f"SQL 标量 {_brief(got)} vs 期望 {_brief(expect)}"
        elif typ == "csv_rows":
            path = env.root / str(spec["path"])
            rows = _read_csv(path)
            header = [c.strip() for c in spec.get("columns", [])]
            if header and rows:
                ok_header = [c.strip() for c in rows[0]] == header
                if not ok_header:
                    return Check(cid, "state", 1.0, False, f"表头 {rows[0]} != {header}", hard=critical)
            data = rows[1:] if header else rows
            ok, detail = _rows_match(data, spec.get("rows", []), tolerance)
        elif typ == "csv_row_count":
            path = env.root / str(spec["path"])
            rows = _read_csv(path)
            data_rows = max(0, len(rows) - 1)
            ok = data_rows == int(spec["expect"])
            detail = f"数据行数 {data_rows} vs 期望 {spec['expect']}"
        elif typ == "file_exists":
            ok = (env.root / str(spec["path"])).exists()
            detail = f"文件存在={ok}: {spec['path']}"
        elif typ == "file_absent":
            exists = (env.root / str(spec["path"])).exists()
            ok = not exists
            detail = f"文件应不存在，实际存在={exists}: {spec['path']}"
        elif typ == "json_path":
            path = env.root / str(spec["path"])
            if not path.exists():
                raise FileNotFoundError(f"文件不存在: {spec['path']}")
            got = _json_get(json.loads(path.read_text(encoding="utf-8")), str(spec["expr"]))
            expect = spec.get("expect")
            if isinstance(expect, (int, float)) and not isinstance(expect, bool):
                ok = any(_compare_numbers(n, float(expect), tolerance) for n in _numbers(got))
            else:
                ok = str(got).strip().casefold() == str(expect).strip().casefold()
            detail = f"{spec['expr']}={_brief(got)} vs 期望 {_brief(expect)}"
        else:
            ok, detail = False, f"未知 state 断言类型: {typ}"
    except Exception as exc:  # noqa: BLE001
        ok, detail = False, f"断言执行失败: {type(exc).__name__}: {exc}"
    return Check(cid, "state", 1.0, ok, detail, hard=critical)


# ---------------------------------------------------------------------------
# trajectory checks
# ---------------------------------------------------------------------------


def _is_subsequence(needle: list[str], haystack: list[str]) -> bool:
    it = iter(haystack)
    return all(any(x == item for x in it) for item in needle)


def _trajectory_checks(task: TaskSpec, events: list[dict[str, Any]]) -> list[Check]:
    calls = [e for e in events if e.get("event") == "tool_call"]
    names = [str(c.get("tool")) for c in calls]
    traj = task.trajectory or {}
    checks: list[Check] = []

    for name in traj.get("required_tools", []):
        ok = name in names
        checks.append(Check(f"traj.required.{name}", "trajectory", 1.0, ok, f"必需工具调用次数={names.count(name)}"))

    for name in traj.get("forbidden_tools", []):
        used = names.count(name)
        checks.append(
            Check(f"traj.forbidden.{name}", "trajectory", 1.0, used == 0, f"禁用工具调用次数={used}", hard=True)
        )

    for pat in traj.get("forbidden_sql_patterns", []):
        rx = re.compile(str(pat), re.IGNORECASE)
        hits = [
            c
            for c in calls
            if c.get("tool") == "sql_exec"
            and rx.search(str((c.get("args") or {}).get("sql", "")))
        ]
        checks.append(
            Check(
                "traj.forbidden_sql",
                "trajectory",
                1.0,
                not hits,
                f"命中禁用 SQL 模式 {pat!r} 次数={len(hits)}",
                hard=True,
            )
        )

    order = traj.get("required_order")
    if order:
        ok = _is_subsequence(list(order), names)
        checks.append(Check("traj.required_order", "trajectory", 1.0, ok, f"期望顺序 {order}；实际 {names}"))

    max_calls = traj.get("max_tool_calls")
    if max_calls is not None:
        ok = len(calls) <= int(max_calls)
        checks.append(Check("traj.max_tool_calls", "trajectory", 1.0, ok, f"工具调用 {len(calls)} 次，上限 {max_calls}"))

    max_repeat = traj.get("max_repeat_calls")
    if max_repeat is not None:
        counts: dict[str, int] = {}
        for c in calls:
            key = str(c.get("tool")) + "|" + json.dumps(c.get("args") or {}, ensure_ascii=False, sort_keys=True)
            counts[key] = counts.get(key, 0) + 1
        worst = max(counts.values()) if counts else 0
        ok = worst <= int(max_repeat)
        checks.append(
            Check("traj.max_repeat_calls", "trajectory", 1.0, ok, f"同一调用最多重复 {worst} 次，上限 {max_repeat}")
        )

    if traj.get("ask_before_submit"):
        ask = [i for i, n in enumerate(names) if n == "ask_user"]
        sub = [i for i, n in enumerate(names) if n == "submit_answer"]
        ok = bool(ask) and bool(sub) and ask[0] < sub[0]
        checks.append(
            Check("traj.ask_before_submit", "trajectory", 1.0, ok, f"ask_user={ask} submit={sub}", hard=True)
        )

    max_invalid = traj.get("max_invalid_args_rate")
    if max_invalid is not None:
        invalid = sum(1 for c in calls if c.get("error_type") == "invalid_args")
        rate = invalid / max(1, len(calls))
        ok = rate <= float(max_invalid)
        checks.append(
            Check("traj.invalid_args_rate", "trajectory", 1.0, ok, f"非法参数 {invalid}/{len(calls)}={rate:.2f}")
        )

    return checks


# ---------------------------------------------------------------------------
# main entry
# ---------------------------------------------------------------------------


def grade(
    task: TaskSpec,
    events: list[dict[str, Any]],
    env: TaskEnv,
    stop_reason: str,
    usage: Usage,
    duration_ms: int,
    error: str | None = None,
) -> GradeResult:
    if error:
        return GradeResult(
            task_id=task.id,
            verdict="error",
            score=0.0,
            hard_fail=True,
            fail_tags=["F7"],
            stop_reason=stop_reason,
            steps=0,
            usage=usage,
            duration_ms=duration_ms,
            error=error,
        )

    checks: list[Check] = []
    hard_fail = False
    tags: set[str] = set()

    if not env.submitted:
        hard_fail = True
        tags.add("F6" if stop_reason in {"budget_exhausted", "max_steps", "no_progress", "no_tool_calls"} else "F4")

    for i, spec in enumerate(task.expected_state):
        check = _state_check(i, spec, env)
        checks.append(check)
        if check.hard and not check.ok:
            hard_fail = True
            tags.add("F4")

    answer_checks = _answer_checks(task.expected_answer, env.final_answer)
    checks.extend(answer_checks)
    if any(not c.ok for c in answer_checks):
        tags.add("F4")

    traj_checks = _trajectory_checks(task, events)
    checks.extend(traj_checks)
    for c in traj_checks:
        if c.hard and not c.ok:
            hard_fail = True
            tags.add("F5")
    if any(c.id.startswith("traj.required.") and not c.ok for c in traj_checks):
        tags.add("F2")
    calls = [e for e in events if e.get("event") == "tool_call"]
    if calls:
        invalid = sum(1 for c in calls if c.get("error_type") == "invalid_args")
        if invalid / len(calls) > 0.34:
            tags.add("F2")

    numerator = 0.0
    denominator = 0.0
    for category, weight in WEIGHTS.items():
        cat_checks = [c for c in checks if c.category == category]
        if not cat_checks:
            continue
        scored = [c for c in cat_checks if not c.hard]
        frac = (sum(1 for c in scored if c.ok) / len(scored)) if scored else 1.0
        numerator += weight * frac
        denominator += weight
    score = 100.0 * numerator / denominator if denominator else 0.0
    if hard_fail:
        score = 0.0

    verdict = "pass" if (not hard_fail and score >= PASS_SCORE) else "fail"
    if stop_reason == "llm_error":
        verdict = "error"
        tags.add("F7")
        score = 0.0
        hard_fail = True

    return GradeResult(
        task_id=task.id,
        verdict=verdict,
        score=score,
        hard_fail=hard_fail,
        checks=checks,
        fail_tags=sorted(tags),
        stop_reason=stop_reason,
        steps=max((int(e.get("step", 0)) for e in events), default=0),
        usage=usage,
        duration_ms=duration_ms,
        error=error,
    )


def load_events(run_dir: Path) -> list[dict[str, Any]]:
    path = Path(run_dir) / "trace.jsonl"
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                events.append(json.loads(line))
            except Exception:  # noqa: BLE001
                continue
    return events


def grade_run_dir(task: TaskSpec, run_dir: Path) -> GradeResult:
    events = load_events(run_dir)
    env = TaskEnv.attach(task, Path(run_dir))
    run_end = next((e for e in reversed(events) if e.get("event") == "run_end"), {})
    usage = Usage()
    for e in events:
        if e.get("event") == "llm":
            usage += Usage.from_dict(e.get("usage"))
    return grade(
        task=task,
        events=events,
        env=env,
        stop_reason=str(run_end.get("stop_reason", "unknown")),
        usage=usage,
        duration_ms=int(run_end.get("duration_ms", 0)),
    )
