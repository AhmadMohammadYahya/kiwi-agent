"""Headless Textual TUI tests for AgentOpsTUI."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from textual.widgets import Input, Static

from agentops_agent.agent import CodingAgent
from agentops_agent.config import AgentConfig
from agentops_agent.tui import ASCII_BANNER, AgentOpsTUI


def _simple_completion(**_kwargs: Any) -> Any:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="Hello from mocked LLM!", tool_calls=None))],
        usage=SimpleNamespace(prompt_tokens=25, completion_tokens=10, total_tokens=35),
    )


@pytest.mark.asyncio
async def test_tui_mounts_with_green_banner_and_handles_commands(tmp_path: Path) -> None:
    agent = CodingAgent(AgentConfig(workspace=tmp_path), completion_fn=_simple_completion)
    app = AgentOpsTUI(agent)

    async with app.run_test(size=(120, 40)) as pilot:
        banner = app.query_one("#banner-art", Static)
        meta = app.query_one("#banner-meta", Static)
        stats = app.query_one("#stats-bar", Static)

        assert ASCII_BANNER.strip() in str(banner.render())
        assert "AgentOps Course Agent" in str(meta.render())
        assert "Tokens:" in str(stats.render())

        prompt_input = app.query_one("#prompt-input", Input)
        prompt_input.value = "/checkpoint tui-snap"
        await pilot.press("enter")
        await pilot.pause()

        cps = agent.list_checkpoints()
        assert len(cps) == 1
        assert cps[0]["label"] == "tui-snap"

        prompt_input.value = "/model gemini/gemini-2.5-flash"
        await pilot.press("enter")
        await pilot.pause()
        assert agent.config.model == "gemini/gemini-2.5-flash"

        prompt_input.value = "Say hello"
        await pilot.press("enter")
        await pilot.pause(0.3)

        assert agent.usage.total_tokens == 35
