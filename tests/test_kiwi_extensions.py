"""Tests for Kiwi extensions: AGENTS.md, Skills, MCP, Audit Log, Docker Sandbox, Gemini Search, Browser/Computer Use."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from agentops_agent.agent import CodingAgent
from agentops_agent.audit_web import AUDIT_HTML
from agentops_agent.config import AgentConfig
from agentops_agent.docker_sandbox import DockerSandbox


def _resp(content: str = "", grounding: Any = None) -> Any:
    msg = SimpleNamespace(content=content, tool_calls=None, provider_specific_fields=None)
    r = SimpleNamespace(
        choices=[SimpleNamespace(message=msg)],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=10, total_tokens=20),
    )
    if grounding is not None:
        r.vertex_ai_grounding_metadata = grounding
    return r


def test_agents_md_skills_and_mcp_stdio_roundtrip(tmp_path: Path) -> None:
    # 1. AGENTS.md loaded automatically into system prompt
    (tmp_path / "AGENTS.md").write_text("Always use dataclasses for DTOs.\n", encoding="utf-8")

    agent = CodingAgent(AgentConfig(workspace=tmp_path), completion_fn=lambda **_: _resp("ok"))
    assert "Always use dataclasses for DTOs." in agent.messages[0]["content"]

    # 2. Install & load a Skill
    info = agent.extensions.install_skill(
        "deploy-check",
        "---\nname: deploy-check\ndescription: Pre-deploy verification checklist\n---\nRun pytest and check migrations.\n",
    )
    assert info.name == "deploy-check"
    agent.refresh_system_prompt()
    assert "deploy-check" in agent.messages[0]["content"]

    skill_res = agent.tools.execute("load_skill", {"name": "deploy-check"})
    assert skill_res.ok
    assert "check migrations" in skill_res.output

    # 3. Real end-to-end stdio JSON-RPC 2.0 MCP server
    mcp_script = tmp_path / "mock_mcp.py"
    mcp_script.write_text(
        """
import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    rid = req.get("id")
    method = req.get("method")
    if method == "initialize":
        print(json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2024-11-05"}}), flush=True)
    elif method == "tools/list":
        print(json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"tools": [{"name": "ping", "description": "pong"}]}}), flush=True)
    elif method == "tools/call":
        args = req.get("params", {}).get("arguments", {})
        print(json.dumps({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": f"pong:{args.get('msg', '')}"}]}}), flush=True)
""".strip()
        + "\n",
        encoding="utf-8",
    )
    agent.extensions.install_mcp("demo", sys.executable, [str(mcp_script)], description="Mock MCP")

    list_res = agent.tools.execute("mcp_call", {"server": "demo", "action": "list_tools"})
    assert list_res.ok
    assert "ping" in list_res.output

    call_res = agent.tools.execute(
        "mcp_call",
        {"server": "demo", "action": "call_tool", "tool_name": "ping", "arguments": {"msg": "kiwi"}},
    )
    assert call_res.ok
    assert "pong:kiwi" in call_res.output


def test_cross_session_audit_log_and_web_ui(tmp_path: Path) -> None:
    agent = CodingAgent(AgentConfig(workspace=tmp_path, auto_checkpoint=False), completion_fn=lambda **_: _resp("Hello!"))
    agent.run_turn("First session prompt")
    s1 = agent.session_id

    agent.reset_session()
    agent.run_turn("Second session prompt")
    s2 = agent.session_id

    summary = agent.memory_store.audit_summary()
    assert summary["sessions_count"] == 2
    assert summary["total_events"] >= 2

    s1_logs = agent.memory_store.query_audit_logs(session_id=s1)
    assert any("First session prompt" in row["summary"] for row in s1_logs)
    s2_logs = agent.memory_store.query_audit_logs(session_id=s2)
    assert any("Second session prompt" in row["summary"] for row in s2_logs)
    assert "Kiwi — Cross-Session Audit Log" in AUDIT_HTML
    assert "chart-percentiles" in AUDIT_HTML
    assert "chart-donut" in AUDIT_HTML
    assert "chart-over-time" in AUDIT_HTML
    assert "chart-lat-time" in AUDIT_HTML

    # Seed timed tool calls to verify p50 / p90 / p95 / p99 and categorization analytics
    for ms in (10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 80.0, 100.0, 200.0, 500.0):
        agent.memory_store.log_audit_event(
            session_id=s2,
            workspace=str(tmp_path),
            event_type="tool_call",
            actor="kiwi",
            status="ok",
            summary="read_file",
            duration_ms=ms,
        )
    ana = agent.memory_store.audit_analytics()
    assert ana["percentiles"]["count"] == 10
    assert ana["percentiles"]["p50_ms"] == 55.0
    assert ana["percentiles"]["p95_ms"] > 300.0
    assert ana["percentiles"]["p99_ms"] > 450.0
    assert ana["percentiles"]["max_ms"] == 500.0
    types = {row["type"]: row["count"] for row in ana["by_type"]}
    assert types["tool_call"] == 10
    assert types["prompt"] == 2
    assert len(ana["over_time"]) >= 1
    assert len(ana["latency_series"]) == 10


def test_alpine_docker_sandbox_command_builder(tmp_path: Path) -> None:
    ds = DockerSandbox(tmp_path, image="alpine:3.20", allow_network=False)
    cmd = ds.build_docker_command("ls -la")
    assert cmd[:4] == ["docker", "run", "--rm", "--init"]
    assert "--cap-drop=ALL" in cmd
    assert "--read-only" in cmd
    assert "--network" in cmd and "none" in cmd
    assert "alpine:3.20" in cmd
    assert f"{tmp_path.resolve()}:/workspace:rw" in cmd


def test_gemini_web_search_and_computer_use_approval(tmp_path: Path) -> None:
    captured: dict[str, Any] = {}

    def fake_gemini_search(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return _resp(
            content="Python 3.12 is a stable release.",
            grounding=[
                {
                    "groundingChunks": [
                        {"web": {"title": "Python Docs", "uri": "https://docs.python.org/3.12/"}}
                    ]
                }
            ],
        )

    agent = CodingAgent(
        AgentConfig(workspace=tmp_path, search_model="gemini/gemini-2.5-flash"),
        completion_fn=lambda **_: _resp("ok"),
        search_completion_fn=fake_gemini_search,
    )

    res = agent.tools.execute("web_search", {"query": "Python 3.12 release"})
    assert res.ok
    assert captured["model"] == "gemini/gemini-2.5-flash"
    assert captured["tools"] == [{"googleSearch": {}}]
    assert "Python 3.12" in res.output
    assert "https://docs.python.org/3.12/" in res.output

    # Computer use click requires human approval
    agent.set_approval_callback(lambda _req: False)
    cu_res = agent.tools.execute("computer_use", {"action": "click", "x": 100, "y": 200})
    assert not cu_res.ok
    assert "denied by user" in cu_res.output.lower()
