"""Tests for memory, checkpointing, context management, and CodingAgent loop."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from agentops_agent.agent import CodingAgent
from agentops_agent.config import AgentConfig
from agentops_agent.events import (
    AgentEvent,
    AssistantMessage,
    StepStarted,
    ToolCallFinished,
    ToolCallStarted,
    UsageUpdated,
)
from agentops_agent.memory import ContextManager


def _fake_response(
    *,
    content: str = "",
    tool_calls: list[dict[str, Any]] | None = None,
    prompt_tokens: int = 100,
    completion_tokens: int = 40,
) -> Any:
    tc_objs = []
    for i, tc in enumerate(tool_calls or []):
        tc_objs.append(
            SimpleNamespace(
                id=f"call_{i}",
                type="function",
                function=SimpleNamespace(
                    name=tc["name"],
                    arguments=json.dumps(tc["arguments"]),
                ),
            )
        )
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content, tool_calls=tc_objs or None)
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        ),
    )


def test_agent_full_tool_loop_and_usage(tmp_path: Path) -> None:
    responses = [
        _fake_response(
            tool_calls=[
                {
                    "name": "write_file",
                    "arguments": {
                        "path": "hello.py",
                        "content": "def greet(name: str) -> str:\n    return f'Hello, {name}!'\n",
                    },
                }
            ]
        ),
        _fake_response(
            tool_calls=[
                {
                    "name": "verify_code",
                    "arguments": {"path": "hello.py"},
                }
            ]
        ),
        _fake_response(content="Created and verified hello.py successfully."),
    ]
    call_idx = {"n": 0}

    def fake_completion(**_kwargs: Any) -> Any:
        resp = responses[call_idx["n"]]
        call_idx["n"] += 1
        return resp

    config = AgentConfig(workspace=tmp_path, model="openai/gpt-4o-mini")
    agent = CodingAgent(config, completion_fn=fake_completion)

    events: list[AgentEvent] = []
    final = agent.run_turn("Create hello.py and verify it", on_event=events.append)

    assert "hello.py" in final
    assert (tmp_path / "hello.py").exists()
    assert agent.usage.llm_calls == 3
    assert agent.usage.tool_calls == 2
    assert agent.usage.total_tokens == 420

    assert any(isinstance(e, StepStarted) for e in events)
    assert any(isinstance(e, ToolCallStarted) and e.tool_name == "write_file" for e in events)
    assert any(isinstance(e, ToolCallFinished) and e.tool_name == "verify_code" and e.ok for e in events)
    assert any(isinstance(e, AssistantMessage) for e in events)
    assert any(isinstance(e, UsageUpdated) for e in events)


def test_checkpoint_and_restore(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("v = 1\n", encoding="utf-8")
    agent = CodingAgent(AgentConfig(workspace=tmp_path), completion_fn=lambda **_: _fake_response(content="ok"))

    cp_id = agent.save_checkpoint("initial")

    # Mutate workspace and add a new file
    (tmp_path / "app.py").write_text("v = 2\n", encoding="utf-8")
    (tmp_path / "extra.py").write_text("extra = True\n", encoding="utf-8")
    agent.messages.append({"role": "user", "content": "temporary change"})

    meta = agent.restore_checkpoint(cp_id)
    assert meta["files_restored"] == 1
    assert meta["files_removed"] == 1
    assert (tmp_path / "app.py").read_text(encoding="utf-8") == "v = 1\n"
    assert not (tmp_path / "extra.py").exists()
    assert len(agent.messages) == 1


def test_cross_session_persistence_and_compaction(tmp_path: Path) -> None:
    config = AgentConfig(workspace=tmp_path)
    agent1 = CodingAgent(config, completion_fn=lambda **_: _fake_response(content="Done!"))
    agent1.memory_store.save_memory("framework", "FastAPI")
    agent1.run_turn("Say done")
    saved_session_id = agent1.session_id

    # New agent instance picks up cross-session memory and can load previous session
    agent2 = CodingAgent(config, completion_fn=lambda **_: _fake_response(content="Loaded!"))
    assert "FastAPI" in agent2.messages[0]["content"]
    loaded = agent2.load_session(saved_session_id)
    assert loaded["session_id"] == saved_session_id
    assert len(agent2.messages) == 3

    # Context compaction
    cm = ContextManager(max_context_tokens=200, keep_recent=4)
    msgs = [{"role": "system", "content": "sys"}]
    for i in range(15):
        msgs.append({"role": "user", "content": f"message {i} " + ("x" * 100)})
        msgs.append({"role": "assistant", "content": f"reply {i} " + ("y" * 100)})
    assert cm.needs_compaction(msgs)
    compacted, note = cm.compact(msgs)
    assert len(compacted) < len(msgs)
    assert "Compacted" in note


def test_dynamic_steps_beyond_25_and_loop_guard(tmp_path: Path) -> None:
    # 1. Verify dynamic mode runs >25 steps cleanly without hard cutoff
    step_num = {"n": 0}

    def long_run_completion(**_kwargs: Any) -> Any:
        step_num["n"] += 1
        n = step_num["n"]
        if n <= 28:
            return _fake_response(
                content=f"Working on item {n}...",
                tool_calls=[
                    {
                        "name": "write_file",
                        "arguments": {"path": f"file_{n}.txt", "content": f"step {n}\n"},
                    }
                ],
            )
        return _fake_response(content="Completed all 28 steps dynamically!")

    agent = CodingAgent(
        AgentConfig(workspace=tmp_path, max_steps=0, auto_checkpoint=False),
        completion_fn=long_run_completion,
    )
    events: list[AgentEvent] = []
    final = agent.run_turn("Do 28 steps", on_event=events.append)
    assert "28 steps" in final
    assert agent.usage.tool_calls == 28
    assert any(isinstance(e, AssistantMessage) and not e.is_final for e in events)
    assert any(isinstance(e, AssistantMessage) and e.is_final for e in events)

    # 2. Verify doom-loop guard stops identical repeating tool calls
    def looping_completion(**_kwargs: Any) -> Any:
        return _fake_response(
            tool_calls=[{"name": "list_files", "arguments": {"path": "."}}]
        )

    loop_agent = CodingAgent(
        AgentConfig(workspace=tmp_path, max_steps=0, repeat_tool_limit=3, auto_checkpoint=False),
        completion_fn=looping_completion,
    )
    res = loop_agent.run_turn("Loop forever")
    assert "identical consecutive tool calls" in res
    assert loop_agent.usage.tool_calls == 3
