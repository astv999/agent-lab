from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_cny: float = 0.0

    def __iadd__(self, other: "Usage") -> "Usage":
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.cost_cny += other.cost_cny
        return self

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cost_cny": round(self.cost_cny, 6),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> "Usage":
        d = d or {}
        return cls(
            prompt_tokens=int(d.get("prompt_tokens", 0)),
            completion_tokens=int(d.get("completion_tokens", 0)),
            cost_cny=float(d.get("cost_cny", 0.0)),
        )


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    raw_args: str = ""
    args_error: str | None = None


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    model: str = ""
    latency_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "content": self.content,
            "tool_calls": [
                {
                    "id": tc.id,
                    "name": tc.name,
                    "args": tc.args,
                    "raw_args": tc.raw_args,
                    "args_error": tc.args_error,
                }
                for tc in self.tool_calls
            ],
            "usage": self.usage.to_dict(),
            "model": self.model,
            "latency_ms": self.latency_ms,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "LLMResponse":
        return cls(
            content=d.get("content", ""),
            tool_calls=[
                ToolCall(
                    id=tc.get("id", ""),
                    name=tc.get("name", ""),
                    args=tc.get("args") or {},
                    raw_args=tc.get("raw_args", ""),
                    args_error=tc.get("args_error"),
                )
                for tc in d.get("tool_calls", [])
            ],
            usage=Usage.from_dict(d.get("usage")),
            model=d.get("model", ""),
            latency_ms=int(d.get("latency_ms", 0)),
        )


@dataclass
class ChatMessage:
    role: str  # system | user | assistant | tool
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None

    def to_openai(self) -> dict[str, Any]:
        if self.role == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": self.content or ""}
            if self.tool_calls:
                calls = []
                for tc in self.tool_calls:
                    args = tc.raw_args if tc.args_error is not None else json.dumps(tc.args, ensure_ascii=False)
                    calls.append(
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {"name": tc.name, "arguments": args or "{}"},
                        }
                    )
                msg["tool_calls"] = calls
            return msg
        if self.role == "tool":
            return {"role": "tool", "tool_call_id": self.tool_call_id or "", "content": self.content}
        return {"role": self.role, "content": self.content}


@dataclass
class TaskSpec:
    id: str
    title: str
    difficulty: str  # L1 | L2 | L3 | L4
    user_turns: list[str]
    env_fixture: str = "base"
    extra_fixture: str | None = None
    capability: list[str] = field(default_factory=list)
    allowed_tools: list[str] = field(default_factory=list)
    max_steps: int = 12
    budget: dict[str, Any] = field(default_factory=dict)
    expected_answer: dict[str, Any] | None = None
    expected_state: list[dict[str, Any]] = field(default_factory=list)
    trajectory: dict[str, Any] = field(default_factory=dict)
    rubric: str = ""
    gold_actions: list[dict[str, Any]] = field(default_factory=list)
    gold_sql: str | None = None
    user_script: list[dict[str, Any]] = field(default_factory=list)
    default_reply: str = "按现有数据自行判断，不要臆造。"
    fail_tags: list[str] = field(default_factory=list)
    version: str = "v1"
    source: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "TaskSpec":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        data = {k: v for k, v in d.items() if k in known}
        if "id" not in data or "title" not in data or "difficulty" not in data:
            raise ValueError(f"task spec 缺少必填字段 id/title/difficulty: {d.get('id')}")
        if not data.get("user_turns"):
            raise ValueError(f"task {data.get('id')} 缺少 user_turns")
        data.setdefault("budget", {})
        if not data["budget"]:
            data["budget"] = {"tokens": 60000, "seconds": 180}
        return cls(**data)

    def to_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}  # type: ignore[attr-defined]


@dataclass
class Check:
    id: str
    category: str  # state | answer | trajectory
    weight: float
    ok: bool
    detail: str = ""
    hard: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "category": self.category,
            "weight": self.weight,
            "ok": self.ok,
            "detail": self.detail,
            "hard": self.hard,
        }


@dataclass
class GradeResult:
    task_id: str
    verdict: str  # pass | fail | error
    score: float
    hard_fail: bool
    checks: list[Check] = field(default_factory=list)
    fail_tags: list[str] = field(default_factory=list)
    stop_reason: str = ""
    steps: int = 0
    usage: Usage = field(default_factory=Usage)
    duration_ms: int = 0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "verdict": self.verdict,
            "score": round(self.score, 2),
            "hard_fail": self.hard_fail,
            "checks": [c.to_dict() for c in self.checks],
            "fail_tags": self.fail_tags,
            "stop_reason": self.stop_reason,
            "steps": self.steps,
            "usage": self.usage.to_dict(),
            "duration_ms": self.duration_ms,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "GradeResult":
        return cls(
            task_id=d.get("task_id", ""),
            verdict=d.get("verdict", "fail"),
            score=float(d.get("score", 0.0)),
            hard_fail=bool(d.get("hard_fail", False)),
            checks=[
                Check(
                    id=c.get("id", ""),
                    category=c.get("category", ""),
                    weight=float(c.get("weight", 0)),
                    ok=bool(c.get("ok", False)),
                    detail=c.get("detail", ""),
                    hard=bool(c.get("hard", False)),
                )
                for c in d.get("checks", [])
            ],
            fail_tags=list(d.get("fail_tags", [])),
            stop_reason=d.get("stop_reason", ""),
            steps=int(d.get("steps", 0)),
            usage=Usage.from_dict(d.get("usage")),
            duration_ms=int(d.get("duration_ms", 0)),
            error=d.get("error"),
        )
