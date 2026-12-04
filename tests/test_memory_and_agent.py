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


def test_network_retry_error_checkpoint_and_session_resume(tmp_path: Path) -> None:
    # 1. Transient error auto-retries and succeeds
    attempts = {"n": 0}

    def flaky_once(**_kwargs: Any) -> Any:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise ConnectionError("Connection reset by peer")
        return _fake_response(content="Recovered after transient error!")

    agent = CodingAgent(
        AgentConfig(workspace=tmp_path, llm_max_retries=2, llm_retry_backoff_s=0.01),
        completion_fn=flaky_once,
    )
    out = agent.run_turn("Test retry")
    assert "Recovered" in out
    assert attempts["n"] == 2
    assert agent.session_status == "completed"

    # 2. Persistent network error saves recovery checkpoint & resumes seamlessly in a new agent
    def always_down(**_kwargs: Any) -> Any:
        raise ConnectionError("503 Service Unavailable")

    down_agent = CodingAgent(
        AgentConfig(workspace=tmp_path, llm_max_retries=1, llm_retry_backoff_s=0.01, auto_checkpoint=True),
        completion_fn=always_down,
    )
    err_out = down_agent.run_turn("Write summary.txt")
    assert "Recovery checkpoint saved" in err_out
    assert down_agent.session_status == "error"
    cps = down_agent.list_checkpoints()
    assert any("auto-error-step-" in c["label"] for c in cps)

    # Resume in a fresh agent instance once network is back
    resumed_agent = CodingAgent(
        AgentConfig(workspace=tmp_path),
        completion_fn=lambda **_: _fake_response(content="Finished after resume!"),
    )
    loaded = resumed_agent.resume_latest_session()
    assert loaded is not None
    assert loaded["session_id"] == down_agent.session_id
    assert resumed_agent.session_status == "error"

    resumed_out = resumed_agent.resume_turn()
    assert "Finished after resume" in resumed_out
    assert resumed_agent.session_status == "completed"


def test_mutation_checkpoint_and_cancellation_recovery(tmp_path: Path) -> None:
    calls = {"n": 0}

    def write_then_cancel(**_kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            return _fake_response(
                tool_calls=[
                    {
                        "name": "write_file",
                        "arguments": {"path": "draft.py", "content": "x = 1\n"},
                    }
                ]
            )
        return _fake_response(content="All done")

    agent = CodingAgent(
        AgentConfig(workspace=tmp_path, auto_checkpoint=True),
        completion_fn=write_then_cancel,
    )

    def stop_after_first_tool(ev: AgentEvent) -> None:
        if isinstance(ev, ToolCallFinished) and ev.tool_name == "write_file":
            agent.request_stop()

    out = agent.run_turn("Create draft.py", on_event=stop_after_first_tool)
    assert "Stopped by user request" in out
    assert agent.session_status == "interrupted"
    labels = [c["label"] for c in agent.list_checkpoints()]
    assert any("auto-mutation-step-" in lbl for lbl in labels)
    assert any("auto-cancelled-step-" in lbl for lbl in labels)

    # Resume the cancelled turn
    final = agent.resume_turn()
    assert "All done" in final
    assert agent.session_status == "completed"


def test_two_pass_compaction_extracts_verbatim_knowledge_before_summarizing() -> None:
    from agentops_agent.memory import EXTRACTED_KNOWLEDGE_HEADER, NARRATIVE_SUMMARY_HEADER

    cm = ContextManager(max_context_tokens=200, keep_recent=4)
    msgs: list[dict[str, Any]] = [
        {"role": "system", "content": "PRIMARY_SYSTEM_PROMPT"},
        {"role": "user", "content": "Must use FastAPI + Postgres on port 5432"},
        {
            "role": "assistant",
            "content": "Creating API module now.",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {
                        "name": "write_file",
                        "arguments": json.dumps({"path": "src/api.py", "content": "app = None"}),
                    },
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "name": "write_file", "content": "Created 'src/api.py'"},
        {
            "role": "assistant",
            "content": "Running tests.",
            "tool_calls": [
                {
                    "id": "c2",
                    "type": "function",
                    "function": {"name": "run_command", "arguments": json.dumps({"command": "pytest -q"})},
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "c2",
            "name": "run_command",
            "content": "[ERROR] Exit code: 1\nAssertionError: status 500",
        },
    ]
    for i in range(6):
        msgs.append({"role": "user", "content": f"follow up {i} " + ("x" * 120)})
        msgs.append({"role": "assistant", "content": f"reply {i} " + ("y" * 120)})

    summarizer_inputs: list[str] = []

    def fake_extract(_raw: str) -> str:
        return "- DB_PORT=5432\n- Endpoint: POST /v1/items"

    def fake_summary(raw: str) -> str:
        summarizer_inputs.append(raw)
        return "- Explored repo and ran initial test cycle."

    compacted, note = cm.compact(msgs, extract_fn=fake_extract, summary_fn=fake_summary)
    assert "verbatim knowledge extraction" in note
    assert compacted[0]["content"] == "PRIMARY_SYSTEM_PROMPT"

    # Oldest 10 conversation messages MUST be preserved intact
    assert compacted[1:11] == msgs[1:11]

    knowledge_msg = next(m["content"] for m in compacted if str(m.get("content", "")).startswith(EXTRACTED_KNOWLEDGE_HEADER))
    summary_msg = next(m["content"] for m in compacted if str(m.get("content", "")).startswith(NARRATIVE_SUMMARY_HEADER))
    assert "Must use FastAPI + Postgres on port 5432" in knowledge_msg
    assert "write_file: src/api.py" in knowledge_msg
    assert "cmd: pytest -q" in knowledge_msg
    assert "AssertionError" in knowledge_msg or "Exit code: 1" in knowledge_msg
    assert "DB_PORT=5432" in knowledge_msg
    assert "Explored repo" in summary_msg

    # Second compaction preserves the same oldest 10 messages and carries forward extracted knowledge
    for i in range(6):
        compacted.append({"role": "user", "content": f"round2 {i} " + ("z" * 120)})
        compacted.append({"role": "assistant", "content": f"round2 reply {i}"})

    compacted2, _ = cm.compact(compacted, summary_fn=fake_summary)
    assert compacted2[0]["content"] == "PRIMARY_SYSTEM_PROMPT"
    assert compacted2[1:11] == msgs[1:11]
    knowledge_msg2 = next(m["content"] for m in compacted2 if str(m.get("content", "")).startswith(EXTRACTED_KNOWLEDGE_HEADER))
    assert "DB_PORT=5432" in knowledge_msg2
    assert "write_file: src/api.py" in knowledge_msg2
    assert EXTRACTED_KNOWLEDGE_HEADER not in summarizer_inputs[-1]
