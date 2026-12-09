from __future__ import annotations

import hashlib
import json
import os
import random
import threading
import time
from pathlib import Path
from typing import Any, Protocol

from .context import estimate_messages, estimate_tokens
from .types import ChatMessage, LLMResponse, ToolCall, Usage


class LLMError(RuntimeError):
    pass


class LLM(Protocol):
    name: str

    def chat(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.0,
    ) -> LLMResponse: ...


class ScriptedLLM:
    """Deterministic mock used by tests, oracle checks and negative oracles.

    Steps look like:
        {"content": "...", "tool_calls": [{"name": "sql_query", "args": {...}}]}
    """

    def __init__(self, steps: list[dict[str, Any]] | None = None, name: str = "mock"):
        self.steps = list(steps or [])
        self.name = name
        self.i = 0

    @classmethod
    def from_actions(cls, actions: list[dict[str, Any]], name: str = "mock") -> "ScriptedLLM":
        steps = [
            {"tool_calls": [{"name": a["tool"], "args": a.get("args", {})}]}
            for a in actions
        ]
        return cls(steps, name=name)

    def chat(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.0,
    ) -> LLMResponse:
        prompt_tokens = estimate_messages(messages, tools)
        if self.i >= len(self.steps):
            return LLMResponse(
                content="（脚本已结束，没有更多动作）",
                usage=Usage(prompt_tokens=prompt_tokens, completion_tokens=8),
                model=self.name,
            )
        step = self.steps[self.i]
        self.i += 1
        calls = []
        for j, spec in enumerate(step.get("tool_calls", [])):
            calls.append(
                ToolCall(
                    id=f"call_{self.i}_{j}",
                    name=spec["name"],
                    args=spec.get("args", {}) or {},
                )
            )
        content = step.get("content", "")
        return LLMResponse(
            content=content,
            tool_calls=calls,
            usage=Usage(
                prompt_tokens=prompt_tokens,
                completion_tokens=estimate_tokens(content),
            ),
            model=self.name,
        )


class OpenAILLM:
    """OpenAI-compatible chat client (DeepSeek, SiliconFlow, OpenAI, ...)."""

    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str = "https://api.deepseek.com",
        name: str | None = None,
        timeout: float = 90.0,
        max_retries: int = 3,
        price_in_per_m: float = 0.0,
        price_out_per_m: float = 0.0,
        max_output_tokens: int = 2048,
        default_headers: dict[str, str] | None = None,
    ):
        from openai import OpenAI

        if not api_key:
            raise LLMError("缺少 API key：请在 .env 或环境变量里设置")
        self.name = name or model
        self.model = model
        self.client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=0,
            default_headers=default_headers or {},
        )
        self.max_retries = max_retries
        self.price_in_per_m = price_in_per_m
        self.price_out_per_m = price_out_per_m
        self.max_output_tokens = max_output_tokens

    def chat(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.0,
    ) -> LLMResponse:
        last: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                t0 = time.perf_counter()
                kwargs: dict[str, Any] = {
                    "model": self.model,
                    "messages": [m.to_openai() for m in messages],
                    "temperature": temperature,
                    "max_tokens": self.max_output_tokens,
                }
                if tools:
                    kwargs["tools"] = tools
                resp = self.client.chat.completions.create(**kwargs)
                latency_ms = int((time.perf_counter() - t0) * 1000)

                choice = resp.choices[0]
                msg = choice.message
                content = msg.content or ""
                calls: list[ToolCall] = []
                for tc in (msg.tool_calls or []):
                    raw = tc.function.arguments or "{}"
                    args: dict[str, Any] = {}
                    args_error: str | None = None
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict):
                            args = parsed
                        else:
                            args = {}
                            args_error = f"arguments 不是 JSON 对象: {type(parsed).__name__}"
                    except Exception as exc:
                        args_error = f"arguments 无法解析为 JSON: {exc}"
                    calls.append(
                        ToolCall(
                            id=tc.id,
                            name=tc.function.name,
                            args=args,
                            raw_args=raw,
                            args_error=args_error,
                        )
                    )

                usage_obj = getattr(resp, "usage", None)
                p_tok = int(getattr(usage_obj, "prompt_tokens", 0) or 0)
                c_tok = int(getattr(usage_obj, "completion_tokens", 0) or 0)
                cost = (
                    p_tok * self.price_in_per_m / 1_000_000
                    + c_tok * self.price_out_per_m / 1_000_000
                )
                return LLMResponse(
                    content=content,
                    tool_calls=calls,
                    usage=Usage(prompt_tokens=p_tok, completion_tokens=c_tok, cost_cny=cost),
                    model=self.model,
                    latency_ms=latency_ms,
                )
            except Exception as exc:  # noqa: BLE001 - network/API errors are retried
                last = exc
                if attempt < self.max_retries:
                    time.sleep(min(2.0 ** attempt, 8.0) + random.random() * 0.5)
        raise LLMError(f"LLM 调用失败（已重试 {self.max_retries} 次）: {last}")


class CachedLLM:
    """Content-addressed response cache.

    Same messages + tools + temperature -> same response, which makes reruns
    cheap and makes regrading/ablation reproducible. The cache never hides a
    change in prompt or tools because both are part of the key.
    """

    def __init__(self, inner: LLM, cache_path: Path):
        self.inner = inner
        self.name = inner.name
        self.cache_path = Path(cache_path)
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self._map: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        if self.cache_path.exists():
            for line in self.cache_path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                    self._map[row["key"]] = row["response"]
                except Exception:
                    continue

    def _key(self, messages: list[ChatMessage], tools: list[dict[str, Any]] | None, temperature: float) -> str:
        payload = {
            "model": self.name,
            "messages": [m.to_openai() for m in messages],
            "tools": tools or [],
            "temperature": temperature,
        }
        return hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()

    def chat(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.0,
    ) -> LLMResponse:
        key = self._key(messages, tools, temperature)
        with self._lock:
            hit = self._map.get(key)
        if hit is not None:
            return LLMResponse.from_dict(hit)
        resp = self.inner.chat(messages, tools, temperature)
        with self._lock:
            self._map[key] = resp.to_dict()
            with open(self.cache_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"key": key, "response": resp.to_dict()}, ensure_ascii=False) + "\n")
        return resp


def load_dotenv(path: Path | str = ".env") -> None:
    """Tiny .env loader (no extra dependency). Existing env vars win."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def load_models_config(path: Path | str) -> dict[str, Any]:
    import yaml

    p = Path(path)
    if not p.exists():
        return {"models": {}}
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {"models": {}}


def build_llm(
    name: str,
    config_path: Path | str = "configs/models.yaml",
    cache_path: Path | str | None = None,
    no_cache: bool = False,
) -> LLM:
    cfg = load_models_config(config_path).get("models", {}).get(name)
    if not cfg:
        raise LLMError(f"未知模型 {name!r}；请在 {config_path} 里注册")
    load_dotenv()
    api_key = os.environ.get(cfg.get("api_key_env", ""), "")
    if not api_key:
        raise LLMError(
            f"环境变量 {cfg.get('api_key_env')} 为空；请把它写进 .env 或当前 shell"
        )
    llm: LLM = OpenAILLM(
        model=cfg.get("model", name),
        api_key=api_key,
        base_url=cfg.get("base_url", "https://api.deepseek.com"),
        name=name,
        timeout=float(cfg.get("timeout", 90)),
        max_retries=int(cfg.get("max_retries", 3)),
        price_in_per_m=float(cfg.get("price_in_per_m", 0.0)),
        price_out_per_m=float(cfg.get("price_out_per_m", 0.0)),
        max_output_tokens=int(cfg.get("max_output_tokens", 2048)),
        default_headers=cfg.get("default_headers") or {},
    )
    if cache_path and not no_cache:
        llm = CachedLLM(llm, Path(cache_path))
    return llm
