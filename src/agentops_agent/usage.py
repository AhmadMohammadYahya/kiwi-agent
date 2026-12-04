"""Token, cost, and timing usage tracker for the coding agent."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class StepUsage:
    """Usage metrics for a single LLM inference step."""

    step: int
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    duration_s: float = 0.0


@dataclass
class UsageTracker:
    """Aggregates token counts, estimated cost, tool calls, and elapsed time."""

    started_at: float = field(default_factory=time.monotonic)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    llm_calls: int = 0
    tool_calls: int = 0
    llm_duration_s: float = 0.0
    tool_duration_s: float = 0.0
    steps: list[StepUsage] = field(default_factory=list)

    def record_llm_call(
        self,
        *,
        step: int,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int | None = None,
        cost_usd: float = 0.0,
        duration_s: float = 0.0,
    ) -> StepUsage:
        total = total_tokens if total_tokens is not None else (prompt_tokens + completion_tokens)
        entry = StepUsage(
            step=step,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total,
            cost_usd=cost_usd,
            duration_s=duration_s,
        )
        self.steps.append(entry)
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        self.total_tokens += total
        self.total_cost_usd += cost_usd
        self.llm_calls += 1
        self.llm_duration_s += duration_s
        return entry

    def record_tool_call(self, duration_ms: float) -> None:
        self.tool_calls += 1
        self.tool_duration_s += duration_ms / 1000.0

    @property
    def elapsed_s(self) -> float:
        return time.monotonic() - self.started_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "total_cost_usd": round(self.total_cost_usd, 6),
            "llm_calls": self.llm_calls,
            "tool_calls": self.tool_calls,
            "llm_duration_s": round(self.llm_duration_s, 3),
            "tool_duration_s": round(self.tool_duration_s, 3),
            "elapsed_s": round(self.elapsed_s, 2),
        }

    def load_dict(self, data: dict[str, Any]) -> None:
        self.prompt_tokens = int(data.get("prompt_tokens", 0))
        self.completion_tokens = int(data.get("completion_tokens", 0))
        self.total_tokens = int(data.get("total_tokens", 0))
        self.total_cost_usd = float(data.get("total_cost_usd", 0.0))
        self.llm_calls = int(data.get("llm_calls", 0))
        self.tool_calls = int(data.get("tool_calls", 0))
        self.llm_duration_s = float(data.get("llm_duration_s", 0.0))
        self.tool_duration_s = float(data.get("tool_duration_s", 0.0))

    def format_compact(self) -> str:
        elapsed = self.elapsed_s
        mins, secs = divmod(int(elapsed), 60)
        time_str = f"{mins:02d}:{secs:02d}"
        return (
            f"Tokens: {self.total_tokens:,} "
            f"(in:{self.prompt_tokens:,} / out:{self.completion_tokens:,})  |  "
            f"Cost: ${self.total_cost_usd:.4f}  |  "
            f"Calls: {self.llm_calls} LLM / {self.tool_calls} tools  |  "
            f"Time: {time_str}"
        )
