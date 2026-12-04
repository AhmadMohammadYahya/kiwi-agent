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
        assert "Kiwi" in str(meta.render())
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

        prompt_input.value = "/max-steps 50"
        await pilot.press("enter")
        await pilot.pause()
        assert agent.config.max_steps == 50

        prompt_input.value = "/max-steps auto"
        await pilot.press("enter")
        await pilot.pause()
        assert agent.config.max_steps == 0

        prompt_input.value = "Say hello"
        await pilot.press("enter")
        await pilot.pause(0.3)

        assert agent.usage.total_tokens == 35
        step_sidebar = app.query_one("#step-status-body", Static)
        assert "Step 1" in str(step_sidebar.render())

        # Clear and /resume should reload the saved session
        old_session = agent.session_id
        prompt_input.value = "/clear"
        await pilot.press("enter")
        await pilot.pause()
        assert agent.session_id != old_session

        prompt_input.value = "/resume"
        await pilot.press("enter")
        await pilot.pause()
        assert agent.session_id == old_session


@pytest.mark.asyncio
async def test_tui_approval_modal_flow(tmp_path: Path) -> None:
    import json

    (tmp_path / "to_delete").mkdir()
    (tmp_path / "to_delete" / "tmp.txt").write_text("bye", encoding="utf-8")

    calls = {"n": 0}

    def tool_then_done(**_kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="Removing temporary folder with your approval.",
                            tool_calls=[
                                SimpleNamespace(
                                    id="call_1",
                                    type="function",
                                    function=SimpleNamespace(
                                        name="run_command",
                                        arguments=json.dumps({"command": "rm -rf to_delete"}),
                                    ),
                                )
                            ],
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=10, completion_tokens=10, total_tokens=20),
            )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="Deleted!", tool_calls=None))],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        )

    agent = CodingAgent(AgentConfig(workspace=tmp_path, auto_checkpoint=False), completion_fn=tool_then_done)
    app = AgentOpsTUI(agent)

    async with app.run_test(size=(120, 40)) as pilot:
        prompt_input = app.query_one("#prompt-input", Input)
        prompt_input.value = "Delete to_delete"
        await pilot.press("enter")
        await pilot.pause(0.25)

        # ApprovalModal should now be active; press 'y' to approve
        await pilot.press("y")
        await pilot.pause(0.35)

        assert not (tmp_path / "to_delete").exists()


@pytest.mark.asyncio
async def test_tui_slash_command_autocomplete(tmp_path: Path) -> None:
    agent = CodingAgent(AgentConfig(workspace=tmp_path), completion_fn=_simple_completion)
    app = AgentOpsTUI(agent)

    async with app.run_test(size=(120, 40)) as pilot:
        prompt_input = app.query_one("#prompt-input", Input)
        menu = app.query_one("#slash-menu", Static)

        # Typing '/ch' opens the slash autocomplete menu with /checkpoint and /checkpoints
        prompt_input.value = "/ch"
        await pilot.pause()
        assert menu.has_class("visible")

        # Arrow down selects the second match (/checkpoints), Tab autocompletes it
        await pilot.press("down")
        await pilot.pause()
        await pilot.press("tab")
        await pilot.pause()
        assert prompt_input.value == "/checkpoints"
        assert not menu.has_class("visible")

        # Typing '/mo' and pressing Tab completes '/model ' (with trailing space for arg)
        prompt_input.value = "/mo"
        await pilot.pause()
        assert menu.has_class("visible")
        await pilot.press("tab")
        await pilot.pause()
        assert prompt_input.value == "/model "


@pytest.mark.asyncio
async def test_tui_plan_mode_markdown_and_subagent_command(tmp_path: Path) -> None:
    def md_completion(**_kwargs: Any) -> Any:
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="# Plan Overview\n\n- Step 1\n- Step 2\n\n```python\nprint('ok')\n```",
                        tool_calls=None,
                    )
                )
            ],
            usage=SimpleNamespace(prompt_tokens=15, completion_tokens=15, total_tokens=30),
        )

    agent = CodingAgent(AgentConfig(workspace=tmp_path, auto_checkpoint=False), completion_fn=md_completion)
    app = AgentOpsTUI(agent)

    async with app.run_test(size=(120, 40)) as pilot:
        prompt_input = app.query_one("#prompt-input", Input)

        # Toggle plan mode on
        prompt_input.value = "/plan on"
        await pilot.press("enter")
        await pilot.pause()
        assert agent.plan_mode is True

        # Call subagent directly by prompt
        prompt_input.value = "/subagent Reviewer | Inspect workspace"
        await pilot.press("enter")
        await pilot.pause(0.35)
        assert agent.usage.llm_calls == 1

        # Toggle plan mode off
        prompt_input.value = "/plan off"
        await pilot.press("enter")
        await pilot.pause()
        assert agent.plan_mode is False
