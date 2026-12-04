"""Tests for Kiwi CoreAgent, built-in research profile, and custom AgentProfile extensibility."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from textual.widgets import Input, Static

from agentops_agent import profiles  # noqa: F401
from agentops_agent.core import (
    AgentConfig,
    AgentProfile,
    CoreAgent,
    ToolResult,
    ToolSpec,
    get_profile,
    list_profiles,
    register_profile,
)
from agentops_agent.tui import KiwiTUI


def _resp(content: str = "", tool_calls: list[dict[str, Any]] | None = None) -> Any:
    tcs = []
    for i, tc in enumerate(tool_calls or []):
        tcs.append(
            SimpleNamespace(
                id=f"c_{i}",
                type="function",
                function=SimpleNamespace(name=tc["name"], arguments=json.dumps(tc["arguments"])),
            )
        )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tcs or None))],
        usage=SimpleNamespace(prompt_tokens=15, completion_tokens=10, total_tokens=25),
    )


def test_research_profile_toolset_and_isolation(tmp_path: Path) -> None:
    names = {p.name for p in list_profiles()}
    assert {"coding", "research", "core"}.issubset(names)

    agent = CoreAgent(
        AgentConfig(workspace=tmp_path, auto_checkpoint=False),
        profile="research",
        completion_fn=lambda **_: _resp("Research report ready."),
    )
    tool_names = set(agent.tools.list_tool_names())
    assert {"web_search", "browser_use", "remember", "recall_memory", "delegate_subagent", "write_file", "read_file"}.issubset(tool_names)
    assert "run_command" not in tool_names
    assert "edit_file" not in tool_names
    assert "Kiwi Research" in agent.profile.display_name


def test_custom_non_coding_profile_and_tool_extension(tmp_path: Path) -> None:
    def _setup_finance_tools(_agent: CoreAgent) -> list[ToolSpec]:
        def calc_roi(cost: float, revenue: float) -> ToolResult:
            roi = ((revenue - cost) / cost) * 100.0 if cost else 0.0
            return ToolResult(ok=True, output=f"ROI: {roi:.1f}%")

        return [
            ToolSpec(
                name="calc_roi",
                description="Calculate return on investment percentage.",
                parameters={
                    "type": "object",
                    "properties": {"cost": {"type": "number"}, "revenue": {"type": "number"}},
                    "required": ["cost", "revenue"],
                },
                handler=calc_roi,
                read_only=True,
            )
        ]

    finance_profile = register_profile(
        AgentProfile(
            name="finance",
            display_name="Kiwi Finance",
            description="Financial analysis agent.",
            system_prompt="You are Kiwi Finance operating in {workspace}.",
            allowed_core_tools=frozenset({"web_search", "remember", "recall_memory"}),
            setup_tools=_setup_finance_tools,
            slash_commands={
                "/ping-fin": ("/ping-fin", "Test custom slash command", lambda _a, arg: f"Finance pong: {arg}")
            },
        )
    )

    calls = {"n": 0}

    def llm(**_kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            return _resp(
                tool_calls=[{"name": "calc_roi", "arguments": {"cost": 100, "revenue": 150}}]
            )
        return _resp(content="Your ROI is **50.0%**.")

    agent = CoreAgent(AgentConfig(workspace=tmp_path, auto_checkpoint=False), profile=get_profile("finance"), completion_fn=llm)
    assert agent.tools.has_tool("calc_roi")
    assert not agent.tools.has_tool("run_command")

    answer = agent.run_turn("Compute ROI for 100 -> 150")
    assert "50.0%" in answer
    assert finance_profile.name == "finance"


@pytest.mark.asyncio
async def test_tui_live_profile_switching(tmp_path: Path) -> None:
    agent = CoreAgent(
        AgentConfig(workspace=tmp_path, auto_checkpoint=False),
        profile="coding",
        completion_fn=lambda **_: _resp("ok"),
    )
    app = KiwiTUI(agent)

    async with app.run_test(size=(120, 40)) as pilot:
        prompt_input = app.query_one("#prompt-input", Input)
        meta = app.query_one("#banner-meta", Static)
        assert "Kiwi" in str(meta.render())
        assert agent.tools.has_tool("run_command")

        # Switch live to research profile inside TUI
        prompt_input.value = "/profile research"
        await pilot.press("enter")
        await pilot.pause()

        assert agent.profile.name == "research"
        assert "Kiwi Research" in str(meta.render())
        assert not agent.tools.has_tool("run_command")
        assert agent.tools.has_tool("web_search")
