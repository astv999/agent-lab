from __future__ import annotations

import json

from .types import ChatMessage, ToolCall


def estimate_tokens(text: str) -> int:
    """Offline token estimate (no tiktoken download, no network).

    Chinese characters are roughly 1 token per 1.5 chars for DeepSeek-style
    tokenizers; ASCII is roughly 1 token per 4 chars. The number is used for
    context budgets, never for billing (billing uses API usage).
    """
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return max(1, int(cjk / 1.5 + other / 4.0))


def tools_tokens(tools: list[dict] | None) -> int:
    if not tools:
        return 0
    return estimate_tokens(json.dumps(tools, ensure_ascii=False)) + 8 * len(tools)


def estimate_messages(messages: list[ChatMessage], tools: list[dict] | None = None) -> int:
    total = tools_tokens(tools)
    for m in messages:
        total += 4
        total += estimate_tokens(m.content)
        for tc in m.tool_calls:
            total += estimate_tokens(tc.name) + estimate_tokens(json.dumps(tc.args, ensure_ascii=False)) + 6
    return total


def _groups(messages: list[ChatMessage]) -> list[list[ChatMessage]]:
    """Group assistant tool-call messages with their tool results, keeping the
    OpenAI request shape valid."""
    groups: list[list[ChatMessage]] = []
    i = 0
    while i < len(messages):
        m = messages[i]
        if m.role == "assistant" and m.tool_calls:
            group = [m]
            i += 1
            while i < len(messages) and messages[i].role == "tool":
                group.append(messages[i])
                i += 1
            groups.append(group)
        else:
            groups.append([m])
            i += 1
    return groups


def compact(messages: list[ChatMessage], max_tokens: int) -> list[ChatMessage]:
    """Cheap two-stage compaction: truncate big tool outputs, then drop the
    oldest dialogue groups while keeping the system prompt and first user turn."""
    if max_tokens <= 0 or estimate_messages(messages) <= max_tokens:
        return messages

    # Stage 1: truncate tool observations.
    trimmed: list[ChatMessage] = []
    for m in messages:
        if m.role == "tool" and len(m.content) > 1600:
            m = ChatMessage(
                role="tool",
                tool_call_id=m.tool_call_id,
                name=m.name,
                content=m.content[:1600] + "\n…（观察结果过长，已截断）",
            )
        trimmed.append(m)
    if estimate_messages(trimmed) <= max_tokens:
        return trimmed

    # Stage 2: drop oldest groups except system + first user turn.
    if len(trimmed) <= 2:
        return trimmed
    prefix = trimmed[:2]
    groups = _groups(trimmed[2:])
    while len(groups) > 2 and estimate_messages(prefix + [m for g in groups for m in g]) > max_tokens:
        groups.pop(0)
    return prefix + [m for g in groups for m in g]
