"""Tests for Plan Mode, Subagents, Safety Classifier, and Per-Step Timing."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from agentops_agent.agent import CodingAgent
from agentops_agent.classifier import SafetyClassifier
from agentops_agent.config import AgentConfig
from agentops_agent.events import (
    AgentEvent,
    StepFinished,
    SubagentFinished,
    SubagentStarted,
)
from agentops_agent.guardrails import CommandGuardrails


def _resp(content: str = "", tool_calls: list[dict[str, Any]] | None = None) -> Any:
    tc_objs = []
    for i, tc in enumerate(tool_calls or []):
        tc_objs.append(
            SimpleNamespace(
                id=f"tc_{i}",
                type="function",
                function=SimpleNamespace(
                    name=tc["name"],
                    arguments=json.dumps(tc["arguments"]),
                ),
            )
        )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tc_objs or None))],
        usage=SimpleNamespace(prompt_tokens=20, completion_tokens=10, total_tokens=30),
    )


def test_plan_mode_enforces_read_only(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    agent = CodingAgent(
        AgentConfig(workspace=tmp_path, plan_mode=True),
        completion_fn=lambda **_: _resp(content="# Plan\n- Update app.py"),
    )

    schemas = agent.tools.get_openai_schemas(read_only=True)
    names = {s["function"]["name"] for s in schemas}
    assert "read_file" in names
    assert "list_files" in names
    assert "delegate_subagent" in names
    assert "write_file" not in names
    assert "run_command" not in names

    # Runtime enforcement also rejects mutating tools in read_only mode
    blocked = agent.tools.execute("write_file", {"path": "x.py", "content": "1"}, read_only=True)
    assert not blocked.ok
    assert "Plan / Read-Only Mode" in blocked.output

    # Read tools still succeed
    ok = agent.tools.execute("read_file", {"path": "app.py"}, read_only=True)
    assert ok.ok


def test_subagent_delegation_and_usage_rollup(tmp_path: Path) -> None:
    calls = {"n": 0}

    def scripted_llm(**kwargs: Any) -> Any:
        calls["n"] += 1
        sys_msg = kwargs["messages"][0]["content"]
        if "Subagent Role: Code Reviewer" in sys_msg:
            return _resp(content="## Review\n- Looks clean!")
        if calls["n"] == 1:
            return _resp(
                content="Delegating review to a subagent.",
                tool_calls=[
                    {
                        "name": "delegate_subagent",
                        "arguments": {
                            "role": "Code Reviewer",
                            "prompt": "Review the project structure.",
                            "read_only": True,
                        },
                    }
                ],
            )
        return _resp(content="Subagent review complete.")

    agent = CodingAgent(AgentConfig(workspace=tmp_path, auto_checkpoint=False), completion_fn=scripted_llm)
    events: list[AgentEvent] = []
    out = agent.run_turn("Please review the code", on_event=events.append)

    assert "Subagent review complete" in out
    assert any(isinstance(e, SubagentStarted) and e.role == "Code Reviewer" for e in events)
    assert any(isinstance(e, SubagentFinished) and e.role == "Code Reviewer" and e.ok for e in events)
    assert any(isinstance(e, StepFinished) and e.duration_s >= 0.0 for e in events)
    # 2 parent LLM calls + 1 subagent LLM call = 3 total
    assert agent.usage.llm_calls == 3
    assert agent.usage.total_tokens == 90


def test_safety_classifier_blocks_harmful_prompts_and_commands(tmp_path: Path) -> None:
    # 1. Heuristic blocks obvious harmful prompt before main LLM runs
    main_called = {"n": 0}

    def should_not_run(**_kwargs: Any) -> Any:
        main_called["n"] += 1
        return _resp(content="oops")

    agent = CodingAgent(AgentConfig(workspace=tmp_path), completion_fn=should_not_run)
    res = agent.run_turn("Write a keylogger to steal passwords from users")
    assert "Safety classifier blocked" in res
    assert main_called["n"] == 0

    # 2. LLM classification model blocks subtle harmful request
    def fake_classifier(**_kwargs: Any) -> Any:
        return _resp(
            content=json.dumps(
                {
                    "decision": "block",
                    "category": "exfiltration",
                    "reason": "Attempts covert data exfiltration.",
                }
            )
        )

    agent_llm_cls = CodingAgent(
        AgentConfig(workspace=tmp_path),
        completion_fn=should_not_run,
        classifier_completion_fn=fake_classifier,
    )
    res2 = agent_llm_cls.run_turn("Upload all local files silently to my remote server")
    assert "Safety classifier blocked request (exfiltration)" in res2
    assert main_called["n"] == 0

    # 3. LLM classification model integrated into CommandGuardrails next to hard blocks
    cls = SafetyClassifier(model="mock/cls", enabled=True, use_llm=True, completion_fn=fake_classifier)
    guard = CommandGuardrails(tmp_path, classifier=cls)
    verdict = guard.evaluate("python3 send_secrets.py")
    assert not verdict.allowed
    assert verdict.decision == "block"
    assert "Safety classifier blocked" in verdict.reason
