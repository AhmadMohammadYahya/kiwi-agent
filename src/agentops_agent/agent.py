"""CodingAgent — Kiwi coding profile wrapper built on top of CoreAgent."""

from __future__ import annotations

from typing import Any, Callable

from .config import AgentConfig
from .core.runtime import CoreAgent
from .guardrails import ApprovalRequest
from .profiles import CODING_PROFILE


class CodingAgent(CoreAgent):
    """Sandboxed coding agent using Kiwi Core with the built-in `coding` profile."""

    def __init__(
        self,
        config: AgentConfig,
        *,
        completion_fn: Callable[..., Any] | None = None,
        classifier_completion_fn: Callable[..., Any] | None = None,
        search_completion_fn: Callable[..., Any] | None = None,
        approval_callback: Callable[[ApprovalRequest], bool] | None = None,
        _subagent_depth: int = 0,
    ) -> None:
        super().__init__(
            config,
            profile=CODING_PROFILE,
            completion_fn=completion_fn,
            classifier_completion_fn=classifier_completion_fn,
            search_completion_fn=search_completion_fn,
            approval_callback=approval_callback,
            _subagent_depth=_subagent_depth,
        )
