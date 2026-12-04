"""Configuration for the AgentOps Course Agent."""

from __future__ import annotations

import os
from pathlib import Path
from pydantic import BaseModel, Field


class AgentConfig(BaseModel):
    """Runtime configuration for the coding agent."""

    workspace: Path = Field(default_factory=lambda: Path.cwd().resolve())
    model: str = Field(
        default_factory=lambda: os.getenv("AGENTOPS_MODEL", "openai/gpt-4o-mini")
    )
    max_steps: int = Field(
        default_factory=lambda: int(os.getenv("AGENTOPS_MAX_STEPS", "0"))
    )  # 0 = dynamic / unlimited (with loop guard & user interrupt)
    repeat_tool_limit: int = 4
    llm_max_retries: int = 2
    llm_retry_backoff_s: float = 1.5
    max_context_tokens: int = Field(
        default_factory=lambda: int(os.getenv("AGENTOPS_MAX_CONTEXT_TOKENS", "32000"))
    )
    command_timeout: int = Field(
        default_factory=lambda: int(os.getenv("AGENTOPS_COMMAND_TIMEOUT", "30"))
    )
    max_file_read_bytes: int = 100_000
    max_command_output_chars: int = 12_000
    temperature: float = 0.1
    state_dir: Path | None = None
    allow_network_commands: bool = False
    auto_checkpoint: bool = True

    def resolved_workspace(self) -> Path:
        return self.workspace.expanduser().resolve()

    def resolved_state_dir(self) -> Path:
        if self.state_dir is not None:
            return self.state_dir.expanduser().resolve()
        return self.resolved_workspace() / ".agentops"
