"""Tests for the coding agent toolset."""

from __future__ import annotations

import sys
from pathlib import Path

from agentops_agent.guardrails import CommandGuardrails
from agentops_agent.memory import MemoryStore
from agentops_agent.sandbox import WorkspaceSandbox
from agentops_agent.tools import ToolRegistry


def _make_registry(tmp_path: Path) -> ToolRegistry:
    sandbox = WorkspaceSandbox(tmp_path)
    guardrails = CommandGuardrails(tmp_path)
    memory = MemoryStore(tmp_path / ".agentops")
    return ToolRegistry(sandbox, guardrails, memory_store=memory)


def test_write_read_edit_list_search(tmp_path: Path) -> None:
    tools = _make_registry(tmp_path)

    # Write
    res = tools.execute(
        "write_file",
        {"path": "pkg/math_utils.py", "content": "def add(a, b):\n    return a + b\n"},
    )
    assert res.ok

    # Read with line range
    res = tools.execute("read_file", {"path": "pkg/math_utils.py", "start_line": 1, "end_line": 2})
    assert res.ok
    assert "1 | def add(a, b):" in res.output

    # Edit
    res = tools.execute(
        "edit_file",
        {
            "path": "pkg/math_utils.py",
            "target": "return a + b",
            "replacement": "return int(a) + int(b)",
        },
    )
    assert res.ok
    assert "+    return int(a) + int(b)" in res.output

    # List files
    res = tools.execute("list_files", {"path": "."})
    assert res.ok
    assert "pkg/math_utils.py" in res.output

    # Search code
    res = tools.execute("search_code", {"query": "int\\(a\\)", "is_regex": True})
    assert res.ok
    assert "pkg/math_utils.py:2:" in res.output


def test_verify_code_and_run_command(tmp_path: Path) -> None:
    tools = _make_registry(tmp_path)

    # Valid python file
    tools.execute("write_file", {"path": "good.py", "content": "x = 1 + 2\nprint(x)\n"})
    res = tools.execute("verify_code", {"path": "good.py"})
    assert res.ok

    # Run python file via run_command
    res = tools.execute("run_command", {"command": f"{sys.executable} good.py"})
    assert res.ok
    assert "3" in res.output

    # Invalid python syntax
    tools.execute("write_file", {"path": "bad.py", "content": "def broken(:\n    pass\n"})
    res = tools.execute("verify_code", {"path": "bad.py"})
    assert not res.ok
    assert "syntax error" in res.output.lower()

    # Hard-blocked command via run_command
    res = tools.execute("run_command", {"command": "rm -rf /"})
    assert not res.ok
    assert "blocked" in res.output.lower()

    # Human approval flow: denied vs approved
    (tmp_path / "scratch_dir").mkdir()
    (tmp_path / "scratch_dir" / "a.txt").write_text("hi", encoding="utf-8")

    # Denied by user
    tools.approval_callback = lambda req: False
    res = tools.execute("run_command", {"command": "rm -rf scratch_dir"})
    assert not res.ok
    assert "denied" in res.output.lower()
    assert (tmp_path / "scratch_dir").exists()

    # Approved by user
    seen_reqs = []

    def approve(req):
        seen_reqs.append(req)
        return True

    tools.approval_callback = approve
    res = tools.execute("run_command", {"command": "rm -rf scratch_dir"})
    assert res.ok
    assert len(seen_reqs) == 1
    assert not (tmp_path / "scratch_dir").exists()


def test_persistent_memory_tools(tmp_path: Path) -> None:
    tools = _make_registry(tmp_path)
    res = tools.execute("remember", {"key": "style", "content": "Use type hints everywhere", "tags": "python"})
    assert res.ok

    res = tools.execute("recall_memory", {"query": "type hints"})
    assert res.ok
    assert "Use type hints everywhere" in res.output
