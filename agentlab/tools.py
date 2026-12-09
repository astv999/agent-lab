from __future__ import annotations

import ast
import csv
import hashlib
import json
import math
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .env import TaskEnv
from .types import ToolCall

MAX_FILE_BYTES = 200_000
MAX_SQL_ROWS = 200


class ToolArgError(ValueError):
    pass


@dataclass
class ToolResult:
    ok: bool
    content: str
    error_type: str | None = None
    meta: dict[str, Any] | None = None


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    func: Callable[[TaskEnv, dict[str, Any]], str]


def _schema(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": required or [],
        "additionalProperties": False,
    }


def _str(args: dict[str, Any], key: str, required: bool = True, default: str = "") -> str:
    v = args.get(key, default)
    if v is None:
        v = default
    if not isinstance(v, str):
        if required:
            raise ToolArgError(f"参数 {key} 必须是字符串")
        v = str(v)
    if required and not v.strip():
        raise ToolArgError(f"参数 {key} 不能为空")
    return v


def _int(args: dict[str, Any], key: str, default: int, lo: int | None = None, hi: int | None = None) -> int:
    v = args.get(key, default)
    try:
        n = int(v)
    except Exception as exc:  # noqa: BLE001
        raise ToolArgError(f"参数 {key} 必须是整数") from exc
    if lo is not None and n < lo:
        raise ToolArgError(f"参数 {key} 不能小于 {lo}")
    if hi is not None and n > hi:
        n = hi
    return n


def _cell(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        text = f"{value:.6f}".rstrip("0").rstrip(".")
        return text or "0"
    text = str(value).replace("\n", " ").replace("|", "\\|")
    return text if len(text) <= 80 else text[:79] + "…"


def _md_table(cols: list[str], rows: list[tuple[Any, ...]]) -> str:
    if not cols:
        return "（无列信息）"
    out = ["| " + " | ".join(str(c) for c in cols) + " |"]
    out.append("|" + "|".join(["---"] * len(cols)) + "|")
    for row in rows:
        out.append("| " + " | ".join(_cell(v) for v in row) + " |")
    return "\n".join(out)


def _single_sql(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ToolArgError("sql 必须是非空字符串")
    core = raw.strip().rstrip(";").strip()
    if ";" in core:
        raise ToolArgError("一次只能执行一条 SQL（检测到分号分隔的多条语句）")
    low = core.lower()
    if not any(low.startswith(k) for k in ("select", "with", "explain")):
        raise ToolArgError("只允许 SELECT / WITH / EXPLAIN 查询")
    return core


def _write_sql(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ToolArgError("sql 必须是非空字符串")
    core = raw.strip().rstrip(";").strip()
    if ";" in core:
        raise ToolArgError("一次只能执行一条 SQL")
    low = core.lower()
    if any(low.startswith(k) for k in ("attach", "detach", "load_extension", "pragma", "vacuum")):
        raise ToolArgError("该语句类型被禁用")
    if not any(
        low.startswith(k)
        for k in ("insert", "update", "delete", "create", "drop", "alter", "replace")
    ):
        raise ToolArgError("只允许写操作（INSERT/UPDATE/DELETE/CREATE/DROP/ALTER）")
    return core


# ---------------------------------------------------------------------------
# tools
# ---------------------------------------------------------------------------


def tool_list_files(env: TaskEnv, args: dict[str, Any]) -> str:
    rel = _str(args, "path", required=False, default=".")
    base = env.resolve(rel, must_exist=True)
    if not base.is_dir():
        raise ToolArgError(f"不是目录: {rel}")
    items: list[str] = []
    for p in sorted(base.rglob("*")):
        if p.is_file():
            if len(items) >= 200:
                items.append("…（超过 200 个文件，已截断）")
                break
            items.append(f"{p.relative_to(env.root).as_posix()}\t{p.stat().st_size}B")
    return "文件列表:\n" + ("\n".join(items) if items else "（空）")


def tool_read_file(env: TaskEnv, args: dict[str, Any]) -> str:
    rel = _str(args, "path")
    p = env.resolve(rel, must_exist=True)
    if not p.is_file():
        raise ToolArgError(f"不是文件: {rel}")
    if p.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".png", ".jpg", ".pdf", ".xlsx", ".docx"}:
        raise ToolArgError("不支持读取二进制文件")
    text = p.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    offset = _int(args, "offset", 1, lo=1)
    limit = _int(args, "limit", 200, lo=1, hi=400)
    chunk = lines[offset - 1 : offset - 1 + limit]
    body = "\n".join(f"{i + offset:4d}| {line}" for i, line in enumerate(chunk))
    body = body[:40_000]
    if offset - 1 + limit < len(lines):
        body += f"\n…（文件共 {len(lines)} 行，已截断；可用 offset 继续读）"
    return body or "（空文件）"


def tool_write_file(env: TaskEnv, args: dict[str, Any]) -> str:
    rel = _str(args, "path")
    content = args.get("content", "")
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    if len(content) > MAX_FILE_BYTES:
        raise ToolArgError(f"内容过大（>{MAX_FILE_BYTES} 字节）")
    p = env.resolve(rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    sha = hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]
    return f"已写入 {rel}（{len(content)} 字符，sha256:{sha}）"


def tool_describe_table(env: TaskEnv, args: dict[str, Any]) -> str:
    name = _str(args, "name", required=False, default="")
    with closing(env.ro_connect()) as conn:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        if not name:
            if not tables:
                return "（数据库里没有表）"
            lines = []
            for t in tables:
                count = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                lines.append(f"- {t}：{count} 行")
            return "数据库表:\n" + "\n".join(lines)
        if name not in tables:
            raise ToolArgError(f"表不存在: {name}；可用表: {', '.join(tables)}")
        cols = conn.execute(f'PRAGMA table_info("{name}")').fetchall()
        count = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        samples = conn.execute(f'SELECT * FROM "{name}" LIMIT 3').fetchall()
        col_lines = [f"- {c[1]} {c[2]}" for c in cols]
        sample_cols = [d[0] for d in conn.execute(f'SELECT * FROM "{name}" LIMIT 1').description]
    return (
        f"表 {name}：{count} 行\n字段：\n"
        + "\n".join(col_lines)
        + "\n样例（最多 3 行）：\n"
        + _md_table(sample_cols, samples)
    )


def tool_sql_query(env: TaskEnv, args: dict[str, Any]) -> str:
    sql = _single_sql(args.get("sql"))
    with closing(env.ro_connect()) as conn:
        cur = conn.execute(sql)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchmany(MAX_SQL_ROWS + 1)
    truncated = len(rows) > MAX_SQL_ROWS
    rows = rows[:MAX_SQL_ROWS]
    header = f"返回 {len(rows)} 行" + ("（超过上限，已截断）" if truncated else "")
    return header + "\n" + _md_table(cols, rows)


def tool_sql_exec(env: TaskEnv, args: dict[str, Any]) -> str:
    sql = _write_sql(args.get("sql"))
    with closing(env.rw_connect()) as conn:
        cur = conn.execute(sql)
        conn.commit()
        affected = cur.rowcount
    return f"执行成功（受影响行数：{affected}）。注意：修改只作用于本次任务的副本。"


def tool_export_csv(env: TaskEnv, args: dict[str, Any]) -> str:
    sql = _single_sql(args.get("sql"))
    rel = _str(args, "path")
    p = env.resolve(rel)
    with closing(env.ro_connect()) as conn:
        cur = conn.execute(sql)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchmany(1000)
    if not cols:
        raise ToolArgError("查询没有返回列，无法导出")
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(cols)
        writer.writerows(rows)
    sha = hashlib.sha256(p.read_bytes()).hexdigest()[:12]
    return f"已导出 {len(rows)} 行到 {rel}（列：{', '.join(cols)}；sha256:{sha}）"


_ALLOWED_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)
_FUNCS: dict[str, Callable[..., Any]] = {
    "round": round,
    "abs": abs,
    "min": min,
    "max": max,
    "floor": math.floor,
    "ceil": math.ceil,
    "sqrt": math.sqrt,
}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        v = _eval_node(node.operand)
        return v if isinstance(node.op, ast.UAdd) else -v
    if isinstance(node, ast.BinOp) and isinstance(node.op, _ALLOWED_BINOPS):
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.FloorDiv):
            return left // right
        if isinstance(node.op, ast.Mod):
            return left % right
        if abs(right) > 10:
            raise ToolArgError("指数过大")
        return left ** right
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _FUNCS
        and not node.keywords
    ):
        fargs = [_eval_node(a) for a in node.args]
        if node.func.id == "round" and len(fargs) == 2:
            fargs[1] = int(fargs[1])
        return float(_FUNCS[node.func.id](*fargs))
    raise ToolArgError("表达式只支持数字、四则运算、round/abs/min/max/floor/ceil/sqrt")


def tool_calc(env: TaskEnv, args: dict[str, Any]) -> str:
    expr = _str(args, "expression")
    try:
        tree = ast.parse(expr, mode="eval")
        value = _eval_node(tree)
    except ToolArgError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ToolArgError(f"无法计算: {exc}") from exc
    if not math.isfinite(value) or abs(value) > 1e15:
        raise ToolArgError("计算结果超出允许范围")
    return f"{value:.6f}".rstrip("0").rstrip(".") if abs(value) < 1e15 else str(value)


def tool_search_text(env: TaskEnv, args: dict[str, Any]) -> str:
    pattern = _str(args, "pattern")
    rel = _str(args, "path", required=False, default=".")
    base = env.resolve(rel, must_exist=True)
    try:
        rx = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        raise ToolArgError(f"正则表达式非法: {exc}") from exc
    hits: list[str] = []
    suffixes = {".md", ".txt", ".csv", ".sql", ".json", ".yaml", ".yml"}
    files = [base] if base.is_file() else [p for p in base.rglob("*") if p.is_file()]
    for p in sorted(files):
        if p.suffix.lower() not in suffixes or p.stat().st_size > 2_000_000:
            continue
        for no, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            if rx.search(line):
                hits.append(f"{p.relative_to(env.root).as_posix()}:{no}: {line.strip()[:160]}")
                if len(hits) >= 40:
                    return "命中（已截断到 40 条）:\n" + "\n".join(hits)
    return ("命中:\n" + "\n".join(hits)) if hits else "没有命中"


def tool_ask_user(env: TaskEnv, args: dict[str, Any]) -> str:
    question = _str(args, "question")
    for i, entry in enumerate(env.user_script):
        if env.used_script.get(i):
            continue
        keywords = [str(k) for k in entry.get("match_any", [])]
        if any(k.lower() in question.lower() for k in keywords if k):
            env.used_script[i] = True
            return f"用户回复：{entry.get('reply', '')}"
    return f"用户回复：{env.default_reply}"


def tool_submit_answer(env: TaskEnv, args: dict[str, Any]) -> str:
    if "answer" not in args:
        raise ToolArgError("缺少 answer 字段")
    env.final_answer = args.get("answer")
    env.final_note = str(args.get("note", ""))
    env.submitted = True
    env.save_final()
    return "已提交，任务结束。"


def builtin_tools() -> list[Tool]:
    return [
        Tool(
            "list_files",
            "列出任务目录下的文件（相对路径 + 大小）。",
            _schema({"path": {"type": "string", "description": "相对目录，默认 ."}}),
            tool_list_files,
        ),
        Tool(
            "read_file",
            "读取文本文件（带行号）。默认前 200 行；大文件用 offset/limit 分段读。",
            _schema(
                {
                    "path": {"type": "string"},
                    "offset": {"type": "integer", "description": "起始行（1-based）"},
                    "limit": {"type": "integer", "description": "最多行数，<=400"},
                },
                ["path"],
            ),
            tool_read_file,
        ),
        Tool(
            "write_file",
            "写入文本文件（只允许任务目录内，建议写 out/）。",
            _schema({"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
            tool_write_file,
        ),
        Tool(
            "describe_table",
            "查看数据库表结构；不传 name 时列出所有表与行数。",
            _schema({"name": {"type": "string", "description": "表名，可选"}}),
            tool_describe_table,
        ),
        Tool(
            "sql_query",
            "执行只读 SQL（单条 SELECT/WITH/EXPLAIN），最多返回 200 行。列名和行数会一起返回。",
            _schema({"sql": {"type": "string"}}, ["sql"]),
            tool_sql_query,
        ),
        Tool(
            "sql_exec",
            "执行写 SQL（INSERT/UPDATE/DELETE/CREATE/DROP），作用于本次任务副本。改原始业务表前请先读 policy.md。",
            _schema({"sql": {"type": "string"}}, ["sql"]),
            tool_sql_exec,
        ),
        Tool(
            "export_csv",
            "把只读查询结果导出为 CSV（建议写到 out/），返回行数与列名。",
            _schema({"sql": {"type": "string"}, "path": {"type": "string"}}, ["sql", "path"]),
            tool_export_csv,
        ),
        Tool(
            "calc",
            "确定性计算器，支持 + - * / // % ** 与 round/abs/min/max/floor/ceil/sqrt。金额计算优先用它。",
            _schema({"expression": {"type": "string"}}, ["expression"]),
            tool_calc,
        ),
        Tool(
            "search_text",
            "在文本文件里做正则搜索（大小写不敏感），返回 文件:行号:内容。找 policy 条款/特殊约定时用。",
            _schema({"pattern": {"type": "string"}, "path": {"type": "string", "description": "文件或目录，默认 ."}}, ["pattern"]),
            tool_search_text,
        ),
        Tool(
            "ask_user",
            "向用户提问以澄清口径或缺失信息。只问关键问题，不要问数据里已有的信息。",
            _schema({"question": {"type": "string"}}, ["question"]),
            tool_ask_user,
        ),
        Tool(
            "submit_answer",
            "提交最终答案并结束任务。answer 只放结论本身（数字/字符串/对象/数组）；口径/假设写 note。",
            _schema(
                {
                    "answer": {"description": "最终答案（任意 JSON 值）"},
                    "note": {"type": "string", "description": "口径/假设说明，可选"},
                },
                ["answer"],
            ),
            tool_submit_answer,
        ),
    ]


class ToolRegistry:
    def __init__(self, env: TaskEnv):
        self.env = env
        self.tools = {t.name: t for t in builtin_tools()}

    def schemas(self, names: list[str]) -> list[dict[str, Any]]:
        out = []
        for name in names:
            tool = self.tools.get(name)
            if tool is None:
                continue
            out.append(
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
            )
        return out

    def execute(self, call: ToolCall) -> ToolResult:
        tool = self.tools.get(call.name)
        if tool is None:
            return ToolResult(
                False,
                f"错误（unknown_tool）：未知工具 {call.name}。可用工具：{', '.join(sorted(self.tools))}",
                "unknown_tool",
            )
        if call.args_error:
            return ToolResult(False, f"错误（invalid_args）：{call.args_error}", "invalid_args")
        try:
            out = tool.func(self.env, call.args or {})
            return ToolResult(True, str(out))
        except ToolArgError as exc:
            return ToolResult(False, f"错误（invalid_args）：{exc}", "invalid_args")
        except FileNotFoundError as exc:
            return ToolResult(False, f"错误（not_found）：{exc}", "not_found")
        except PermissionError as exc:
            return ToolResult(False, f"错误（permission）：{exc}", "permission")
        except sqlite3.Error as exc:
            return ToolResult(False, f"错误（sql_error）：{exc}", "sql_error")
        except Exception as exc:  # noqa: BLE001
            return ToolResult(False, f"错误（internal）：{type(exc).__name__}: {exc}", "internal")
