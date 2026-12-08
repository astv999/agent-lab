from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from .context import compact
from .env import TaskEnv
from .llm import LLM
from .prompts import SYSTEM_PROMPT_V1
from .tools import ToolRegistry
from .trace import Tracer
from .types import ChatMessage, Usage


@dataclass
class AgentResult:
    final_answer: Any
    steps: int
    usage: Usage = field(default_factory=Usage)
    stop_reason: str = ""
    duration_ms: int = 0


def run_task(
    task,
    llm: LLM,
    env: TaskEnv,
    tracer: Tracer,
    system_prompt: str = SYSTEM_PROMPT_V1,
    temperature: float = 0.0,
) -> AgentResult:
    registry = ToolRegistry(env)
    schemas = registry.schemas(task.allowed_tools)
    messages: list[ChatMessage] = [
        ChatMessage(role="system", content=system_prompt),
        ChatMessage(role="user", content=task.user_turns[0]),
    ]
    budget_tokens = int(task.budget.get("tokens", 60000))
    usage = Usage()
    nudges = 0
    last_sig: tuple[str, str] | None = None
    same_sig = 0
    err_streak = 0
    stop = "max_steps"
    step = 0
    t0 = time.perf_counter()

    tracer.emit(
        "run_start",
        task_id=task.id,
        env_hash=env.env_hash,
        allowed_tools=list(task.allowed_tools),
        budget=task.budget,
    )

    try:
        for step in range(1, task.max_steps + 1):
            used = usage.prompt_tokens + usage.completion_tokens
            if used > budget_tokens:
                stop = "budget_exhausted"
                break
            messages = compact(messages, max(1500, budget_tokens - used))
            try:
                resp = llm.chat(messages, schemas, temperature)
            except Exception as exc:  # noqa: BLE001
                tracer.emit("error", step=step, where="llm", error=f"{type(exc).__name__}: {exc}")
                stop = "llm_error"
                break

            usage += resp.usage
            tracer.emit(
                "llm",
                step=step,
                model=resp.model,
                usage=resp.usage.to_dict(),
                content=resp.content[:2000],
                tool_calls=[
                    {"id": tc.id, "name": tc.name, "args": tc.args, "args_error": tc.args_error}
                    for tc in resp.tool_calls
                ],
                latency_ms=resp.latency_ms,
            )
            messages.append(
                ChatMessage(role="assistant", content=resp.content, tool_calls=resp.tool_calls)
            )

            if not resp.tool_calls:
                nudges += 1
                tracer.emit("no_tool_call", step=step, nudges=nudges)
                if nudges > 2:
                    stop = "no_tool_calls"
                    break
                messages.append(
                    ChatMessage(
                        role="user",
                        content="请继续：调用工具完成任务，或用 submit_answer 提交答案。",
                    )
                )
                continue

            for call in resp.tool_calls:
                sig = (call.name, json.dumps(call.args, ensure_ascii=False, sort_keys=True))
                same_sig = same_sig + 1 if sig == last_sig else 1
                last_sig = sig

                t1 = time.perf_counter()
                result = registry.execute(call)
                latency_ms = int((time.perf_counter() - t1) * 1000)
                obs_ref = ""
                if len(result.content) > 2000:
                    obs_ref = tracer.save_obs(step, call.name, result.content)
                tracer.emit(
                    "tool_call",
                    step=step,
                    tool=call.name,
                    args=call.args,
                    args_error=call.args_error,
                    ok=result.ok,
                    error_type=result.error_type,
                    latency_ms=latency_ms,
                    content_preview=result.content[:2000],
                    obs_ref=obs_ref,
                )
                messages.append(
                    ChatMessage(
                        role="tool",
                        content=result.content,
                        tool_call_id=call.id,
                        name=call.name,
                    )
                )
                err_streak = err_streak + 1 if not result.ok else 0

            if env.submitted:
                stop = "submitted"
                break

            if same_sig >= 3:
                tracer.emit("stuck", step=step, tool=last_sig[0] if last_sig else "")
                stop = "no_progress"
                break

            if err_streak >= 3:
                messages.append(
                    ChatMessage(
                        role="user",
                        content="连续 3 次工具报错：先读错误信息，换一种参数或换工具，不要重复同样的调用。",
                    )
                )
                err_streak = 0
        else:
            stop = "max_steps"
    finally:
        duration_ms = int((time.perf_counter() - t0) * 1000)
        tracer.emit(
            "run_end",
            steps=step,
            stop_reason=stop,
            submitted=env.submitted,
            final_answer=env.final_answer,
            usage=usage.to_dict(),
            duration_ms=duration_ms,
        )
        tracer.close()

    return AgentResult(
        final_answer=env.final_answer,
        steps=step,
        usage=usage,
        stop_reason=stop,
        duration_ms=duration_ms,
    )
