"""Typed observability events emitted during coding agent execution."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AgentEvent:
    """Base class for all agent lifecycle events."""


@dataclass
class StepStarted(AgentEvent):
    step: int
    max_steps: int  # 0 means dynamic / unlimited
    context_tokens: int


@dataclass
class StepFinished(AgentEvent):
    step: int
    duration_s: float
    llm_duration_s: float
    tool_duration_s: float
    tool_count: int


@dataclass
class SubagentStarted(AgentEvent):
    role: str
    prompt: str
    read_only: bool = True


@dataclass
class SubagentFinished(AgentEvent):
    role: str
    ok: bool
    summary: str
    duration_s: float


@dataclass
class ToolCallStarted(AgentEvent):
    step: int
    tool_name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolCallFinished(AgentEvent):
    step: int
    tool_name: str
    ok: bool
    output: str
    duration_ms: float


@dataclass
class AssistantMessage(AgentEvent):
    step: int
    content: str
    is_final: bool = True


@dataclass
class UsageUpdated(AgentEvent):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    total_cost_usd: float
    llm_calls: int
    tool_calls: int
    elapsed_s: float


@dataclass
class SystemNotice(AgentEvent):
    message: str
    level: str = "info"  # info | warning | success


@dataclass
class AgentError(AgentEvent):
    message: str
