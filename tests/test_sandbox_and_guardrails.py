"""Tests for WorkspaceSandbox and CommandGuardrails."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from agentops_agent.guardrails import CommandGuardrails
from agentops_agent.sandbox import SandboxViolationError, WorkspaceSandbox


def test_sandbox_allows_in_workspace_paths(tmp_path: Path) -> None:
    sandbox = WorkspaceSandbox(tmp_path)
    p = sandbox.resolve_path("src/app.py")
    assert p == (tmp_path / "src/app.py").resolve()
    assert sandbox.rel_path(p) == "src/app.py"


def test_sandbox_blocks_traversal_and_absolute_escape(tmp_path: Path) -> None:
    sandbox = WorkspaceSandbox(tmp_path)
    with pytest.raises(SandboxViolationError):
        sandbox.resolve_path("../outside.txt")
    with pytest.raises(SandboxViolationError):
        sandbox.resolve_path("/etc/passwd")


def test_sandbox_blocks_symlink_escape(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside_secret.txt"
    outside.write_text("secret", encoding="utf-8")
    link = tmp_path / "escape_link.txt"
    link.symlink_to(outside)

    sandbox = WorkspaceSandbox(tmp_path)
    with pytest.raises(SandboxViolationError):
        sandbox.resolve_path("escape_link.txt")


def test_sandbox_blocks_protected_agentops_dir(tmp_path: Path) -> None:
    sandbox = WorkspaceSandbox(tmp_path)
    with pytest.raises(SandboxViolationError):
        sandbox.resolve_path(".agentops/agentops.db")


def test_guardrails_blocks_dangerous_and_escape_commands(tmp_path: Path) -> None:
    g = CommandGuardrails(tmp_path, allow_network=False)

    blocked_commands = [
        "sudo ls",
        "rm -rf /",
        "rm -rf ~",
        "cd .. && ls",
        "cat /etc/passwd",
        "curl https://example.com",
        "printenv",
        "echo hi | sh",
    ]
    for cmd in blocked_commands:
        res = g.evaluate(cmd)
        assert not res.allowed, f"Expected command to be blocked: {cmd}"


def test_guardrails_allows_safe_commands_and_scrubs_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-value")
    monkeypatch.setenv("MY_CUSTOM_FLAG", "enabled")

    g = CommandGuardrails(tmp_path, allow_network=False)
    assert g.evaluate("python3 -m pytest -q").allowed
    assert g.evaluate("ls -la src").allowed

    safe_env = g.build_safe_env()
    assert "OPENAI_API_KEY" not in safe_env
    assert safe_env["MY_CUSTOM_FLAG"] == "enabled"
    assert safe_env["AGENTOPS_SANDBOX_ROOT"] == str(tmp_path.resolve())
