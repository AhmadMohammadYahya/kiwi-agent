"""Sandboxed toolset for the AgentOps Course Coding Agent."""

from __future__ import annotations

import difflib
import fnmatch
import json
import py_compile
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .guardrails import ApprovalRequest, CommandGuardrails
from .sandbox import SandboxViolationError, WorkspaceSandbox


@dataclass
class ToolResult:
    """Standardized result returned by every agent tool."""

    ok: bool
    output: str
    duration_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_message_content(self) -> str:
        prefix = "" if self.ok else "[ERROR] "
        return f"{prefix}{self.output}"


def _is_binary_file(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            chunk = fh.read(4096)
        return b"\x00" in chunk
    except OSError:
        return True


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    omitted = len(text) - limit
    return (
        f"{text[:half]}\n\n... [{omitted} characters omitted] ...\n\n{text[-half:]}"
    )


class ToolRegistry:
    """Executes coding agent tools within a sandboxed workspace."""

    def __init__(
        self,
        sandbox: WorkspaceSandbox,
        guardrails: CommandGuardrails,
        *,
        memory_store: Any | None = None,
        approval_callback: Callable[[ApprovalRequest], bool] | None = None,
        command_timeout: int = 30,
        max_file_read_bytes: int = 100_000,
        max_command_output_chars: int = 12_000,
    ) -> None:
        self.sandbox = sandbox
        self.guardrails = guardrails
        self.memory_store = memory_store
        self.approval_callback = approval_callback
        self.command_timeout = command_timeout
        self.max_file_read_bytes = max_file_read_bytes
        self.max_command_output_chars = max_command_output_chars

        self._handlers: dict[str, Callable[..., ToolResult]] = {
            "read_file": self.read_file,
            "list_files": self.list_files,
            "write_file": self.write_file,
            "edit_file": self.edit_file,
            "search_code": self.search_code,
            "run_command": self.run_command,
            "verify_code": self.verify_code,
            "remember": self.remember,
            "recall_memory": self.recall_memory,
        }

    def get_openai_schemas(self) -> list[dict[str, Any]]:
        """Return LiteLLM / OpenAI-compatible function tool schemas."""
        return [
            {
                "type": "function",
                "function": {
                    "name": "read_file",
                    "description": "Read a text file from the workspace with line numbers.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Relative path inside the workspace."},
                            "start_line": {"type": "integer", "description": "1-based start line (optional)."},
                            "end_line": {"type": "integer", "description": "1-based inclusive end line (optional)."},
                        },
                        "required": ["path"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_files",
                    "description": "List files and directories in the workspace.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Subdirectory path (default '.')."},
                            "glob_pattern": {"type": "string", "description": "Optional filename glob filter (default '*')."},
                            "recursive": {"type": "boolean", "description": "Recurse into subdirectories (default true)."},
                            "max_results": {"type": "integer", "description": "Maximum entries to return (default 200)."},
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "write_file",
                    "description": "Create or overwrite a file in the workspace. Parent directories are created automatically.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Relative path inside the workspace."},
                            "content": {"type": "string", "description": "Full content to write."},
                            "overwrite": {"type": "boolean", "description": "Allow overwriting an existing file (default true)."},
                        },
                        "required": ["path", "content"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "edit_file",
                    "description": "Edit an existing file by replacing an exact target snippet with replacement text.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Relative path inside the workspace."},
                            "target": {"type": "string", "description": "Exact existing text to replace."},
                            "replacement": {"type": "string", "description": "Replacement text."},
                            "replace_all": {"type": "boolean", "description": "Replace all occurrences (default false; requires unique match when false)."},
                        },
                        "required": ["path", "target", "replacement"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_code",
                    "description": "Search for a text or regex pattern across files in the workspace.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "Text or regex pattern to search for."},
                            "path": {"type": "string", "description": "Subdirectory or file to search (default '.')."},
                            "is_regex": {"type": "boolean", "description": "Treat query as a regular expression (default false)."},
                            "case_sensitive": {"type": "boolean", "description": "Case-sensitive search (default false)."},
                            "file_glob": {"type": "string", "description": "Filename filter glob (default '*')."},
                            "max_results": {"type": "integer", "description": "Maximum matching lines (default 100)."},
                        },
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "run_command",
                    "description": "Run a shell command inside the sandboxed workspace subject to safety guardrails.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "command": {"type": "string", "description": "Shell command to execute."},
                            "timeout": {"type": "integer", "description": "Timeout in seconds (optional)."},
                        },
                        "required": ["command"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "verify_code",
                    "description": "Verify written code via syntax checking, test execution, or a custom verification command.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Optional relative file or directory path to verify."},
                            "command": {"type": "string", "description": "Optional explicit verification command (e.g. 'pytest' or 'python main.py')."},
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "remember",
                    "description": "Save an important fact, preference, or architectural note to persistent cross-session memory.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "key": {"type": "string", "description": "Short unique identifier for this memory."},
                            "content": {"type": "string", "description": "Fact or note to remember across sessions."},
                            "tags": {"type": "string", "description": "Optional comma-separated tags."},
                        },
                        "required": ["key", "content"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "recall_memory",
                    "description": "Search or list persistent cross-session memories.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "Optional search keyword (empty returns recent memories)."},
                            "limit": {"type": "integer", "description": "Maximum memories to return (default 10)."},
                        },
                        "required": [],
                    },
                },
            },
        ]

    def execute(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        """Dispatch a tool call by name with timing and error handling."""
        start = time.perf_counter()
        handler = self._handlers.get(name)
        if handler is None:
            return ToolResult(ok=False, output=f"Unknown tool: '{name}'")

        try:
            result = handler(**arguments)
        except SandboxViolationError as exc:
            result = ToolResult(ok=False, output=f"Sandbox violation: {exc}")
        except TypeError as exc:
            result = ToolResult(ok=False, output=f"Invalid arguments for '{name}': {exc}")
        except Exception as exc:  # noqa: BLE001
            result = ToolResult(ok=False, output=f"Tool '{name}' failed: {exc}")

        result.duration_ms = round((time.perf_counter() - start) * 1000, 2)
        return result

    # ------------------------------------------------------------------
    # Tool implementations
    # ------------------------------------------------------------------

    def read_file(
        self,
        path: str,
        start_line: int | None = None,
        end_line: int | None = None,
    ) -> ToolResult:
        resolved = self.sandbox.resolve_path(path, must_exist=True)
        if resolved.is_dir():
            return ToolResult(ok=False, output=f"'{path}' is a directory, not a file.")
        if _is_binary_file(resolved):
            return ToolResult(ok=False, output=f"'{path}' appears to be a binary file.")

        size = resolved.stat().st_size
        if size > self.max_file_read_bytes and start_line is None and end_line is None:
            raw_bytes = resolved.read_bytes()[: self.max_file_read_bytes]
            text = raw_bytes.decode("utf-8", errors="replace")
            truncated_note = f"\n... [Truncated at {self.max_file_read_bytes} bytes; use start_line/end_line to read more]"
        else:
            text = resolved.read_text(encoding="utf-8", errors="replace")
            truncated_note = ""

        lines = text.splitlines()
        total_lines = len(lines)
        s = max(1, start_line or 1)
        e = min(total_lines, end_line or total_lines)
        if s > total_lines and total_lines > 0:
            return ToolResult(
                ok=False,
                output=f"start_line {s} exceeds total line count ({total_lines}) in '{path}'.",
            )

        selected = lines[s - 1 : e]
        numbered = "\n".join(f"{idx:>4} | {line}" for idx, line in enumerate(selected, start=s))
        header = f"File: {self.sandbox.rel_path(resolved)} (lines {s}-{e} of {total_lines})\n"
        return ToolResult(
            ok=True,
            output=f"{header}{numbered}{truncated_note}",
            metadata={"path": self.sandbox.rel_path(resolved), "total_lines": total_lines},
        )

    def list_files(
        self,
        path: str = ".",
        glob_pattern: str = "*",
        recursive: bool = True,
        max_results: int = 200,
    ) -> ToolResult:
        resolved = self.sandbox.resolve_path(path, must_exist=True)
        if not resolved.is_dir():
            return ToolResult(ok=False, output=f"'{path}' is not a directory.")

        entries: list[str] = []
        iterator = resolved.rglob("*") if recursive else resolved.iterdir()
        for item in sorted(iterator):
            if self.sandbox.is_ignored(item):
                continue
            if not fnmatch.fnmatch(item.name, glob_pattern):
                continue
            rel = self.sandbox.rel_path(item)
            if item.is_dir():
                entries.append(f"{rel}/")
            else:
                size = item.stat().st_size
                entries.append(f"{rel} ({size} B)")
            if len(entries) >= max_results:
                entries.append(f"... [truncated at {max_results} entries]")
                break

        if not entries:
            return ToolResult(ok=True, output=f"No files found in '{self.sandbox.rel_path(resolved)}'.")
        return ToolResult(
            ok=True,
            output="\n".join(entries),
            metadata={"count": len(entries)},
        )

    def write_file(
        self,
        path: str,
        content: str,
        overwrite: bool = True,
    ) -> ToolResult:
        resolved = self.sandbox.resolve_path(path, must_exist=False)
        if resolved.exists() and resolved.is_dir():
            return ToolResult(ok=False, output=f"Cannot write to directory '{path}'.")
        if resolved.exists() and not overwrite:
            return ToolResult(ok=False, output=f"File '{path}' already exists and overwrite=False.")

        old_text = resolved.read_text(encoding="utf-8", errors="replace") if resolved.exists() else None
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(content, encoding="utf-8")

        rel = self.sandbox.rel_path(resolved)
        line_count = len(content.splitlines())
        if old_text is None:
            return ToolResult(
                ok=True,
                output=f"Created '{rel}' ({line_count} lines, {len(content)} bytes).",
                metadata={"path": rel, "action": "created"},
            )

        diff = "".join(
            difflib.unified_diff(
                old_text.splitlines(keepends=True),
                content.splitlines(keepends=True),
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
                n=2,
            )
        )
        summary = f"Updated '{rel}' ({line_count} lines)."
        if diff:
            summary += f"\n{_truncate(diff, 3000)}"
        return ToolResult(
            ok=True,
            output=summary,
            metadata={"path": rel, "action": "updated"},
        )

    def edit_file(
        self,
        path: str,
        target: str,
        replacement: str,
        replace_all: bool = False,
    ) -> ToolResult:
        resolved = self.sandbox.resolve_path(path, must_exist=True)
        if resolved.is_dir():
            return ToolResult(ok=False, output=f"'{path}' is a directory.")
        if not target:
            return ToolResult(ok=False, output="target text must not be empty.")

        original = resolved.read_text(encoding="utf-8", errors="replace")
        occurrences = original.count(target)
        if occurrences == 0:
            return ToolResult(
                ok=False,
                output=f"Target snippet not found in '{self.sandbox.rel_path(resolved)}'.",
            )
        if occurrences > 1 and not replace_all:
            return ToolResult(
                ok=False,
                output=(
                    f"Target snippet matched {occurrences} times in '{self.sandbox.rel_path(resolved)}'. "
                    "Provide more surrounding context or set replace_all=true."
                ),
            )

        updated = original.replace(target, replacement) if replace_all else original.replace(target, replacement, 1)
        resolved.write_text(updated, encoding="utf-8")

        rel = self.sandbox.rel_path(resolved)
        diff = "".join(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                updated.splitlines(keepends=True),
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
                n=2,
            )
        )
        return ToolResult(
            ok=True,
            output=f"Edited '{rel}' ({occurrences if replace_all else 1} replacement(s)).\n{_truncate(diff, 3000)}",
            metadata={"path": rel, "replacements": occurrences if replace_all else 1},
        )

    def search_code(
        self,
        query: str,
        path: str = ".",
        is_regex: bool = False,
        case_sensitive: bool = False,
        file_glob: str = "*",
        max_results: int = 100,
    ) -> ToolResult:
        if not query:
            return ToolResult(ok=False, output="Search query must not be empty.")

        resolved = self.sandbox.resolve_path(path, must_exist=True)
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            pattern = re.compile(query if is_regex else re.escape(query), flags)
        except re.error as exc:
            return ToolResult(ok=False, output=f"Invalid regex pattern: {exc}")

        files = [resolved] if resolved.is_file() else sorted(resolved.rglob("*"))
        matches: list[str] = []

        for file_path in files:
            if not file_path.is_file() or self.sandbox.is_ignored(file_path):
                continue
            if not fnmatch.fnmatch(file_path.name, file_glob):
                continue
            if _is_binary_file(file_path):
                continue
            try:
                content = file_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

            rel = self.sandbox.rel_path(file_path)
            for line_no, line in enumerate(content.splitlines(), start=1):
                if pattern.search(line):
                    matches.append(f"{rel}:{line_no}: {line.strip()}")
                    if len(matches) >= max_results:
                        matches.append(f"... [truncated at {max_results} matches]")
                        return ToolResult(
                            ok=True,
                            output="\n".join(matches),
                            metadata={"matches": max_results, "truncated": True},
                        )

        if not matches:
            return ToolResult(ok=True, output=f"No matches found for '{query}'.", metadata={"matches": 0})
        return ToolResult(
            ok=True,
            output="\n".join(matches),
            metadata={"matches": len(matches), "truncated": False},
        )

    def run_command(self, command: str, timeout: int | None = None) -> ToolResult:
        verdict = self.guardrails.evaluate(command)
        if verdict.decision == "block":
            return ToolResult(
                ok=False,
                output=verdict.reason,
                metadata={"guardrail": "blocked", "risk_level": verdict.risk_level},
            )

        approved_by_human = False
        if verdict.decision == "ask_approval":
            if self.approval_callback is None:
                return ToolResult(
                    ok=False,
                    output=f"{verdict.reason} (no human approver configured; blocked by default).",
                    metadata={"guardrail": "approval_required", "risk_level": verdict.risk_level},
                )
            req = ApprovalRequest(
                command=command,
                reason=verdict.reason,
                risk_level=verdict.risk_level,
            )
            if not self.approval_callback(req):
                return ToolResult(
                    ok=False,
                    output=f"Command denied by user: {verdict.reason}",
                    metadata={"guardrail": "denied_by_user", "risk_level": verdict.risk_level},
                )
            approved_by_human = True

        effective_timeout = min(timeout or self.command_timeout, 120)
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=str(self.sandbox.root),
                env=self.guardrails.build_safe_env(),
                capture_output=True,
                text=True,
                timeout=effective_timeout,
            )
        except subprocess.TimeoutExpired:
            return ToolResult(
                ok=False,
                output=f"Command timed out after {effective_timeout}s: {command}",
                metadata={"timeout": effective_timeout},
            )

        combined = ""
        if proc.stdout:
            combined += f"STDOUT:\n{proc.stdout}"
        if proc.stderr:
            if combined:
                combined += "\n"
            combined += f"STDERR:\n{proc.stderr}"
        if not combined:
            combined = "(no output)"

        combined = _truncate(combined, self.max_command_output_chars)
        return ToolResult(
            ok=(proc.returncode == 0),
            output=f"Exit code: {proc.returncode}\n{combined}",
            metadata={
                "exit_code": proc.returncode,
                "risk_level": verdict.risk_level,
                "approved_by_human": approved_by_human,
            },
        )

    def verify_code(
        self,
        path: str | None = None,
        command: str | None = None,
    ) -> ToolResult:
        """Verify syntax, run tests, or run a custom verification command."""
        if command:
            return self.run_command(command)

        if path:
            resolved = self.sandbox.resolve_path(path, must_exist=True)
            rel = self.sandbox.rel_path(resolved)

            if resolved.is_file():
                suffix = resolved.suffix.lower()
                if suffix == ".py":
                    try:
                        py_compile.compile(str(resolved), doraise=True)
                    except py_compile.PyCompileError as exc:
                        return ToolResult(ok=False, output=f"Python syntax error in '{rel}':\n{exc}")

                    # If it's a pytest file, run pytest on it automatically.
                    if resolved.name.startswith("test_") or resolved.name.endswith("_test.py"):
                        return self.run_command(f"{sys.executable} -m pytest -q {rel}")
                    return ToolResult(ok=True, output=f"Python syntax check passed for '{rel}'.")

                if suffix == ".json":
                    try:
                        json.loads(resolved.read_text(encoding="utf-8"))
                        return ToolResult(ok=True, output=f"JSON validation passed for '{rel}'.")
                    except json.JSONDecodeError as exc:
                        return ToolResult(ok=False, output=f"Invalid JSON in '{rel}': {exc}")

                if suffix in {".js", ".mjs", ".cjs"}:
                    return self.run_command(f"node --check {rel}")

                return ToolResult(ok=True, output=f"File '{rel}' exists ({resolved.stat().st_size} bytes); no specific verifier for '{suffix}'.")

            # Directory target: run pytest if Python tests exist
            return self.run_command(f"{sys.executable} -m pytest -q {rel}")

        # Default workspace verification: pytest if tests exist, else compileall
        if (self.sandbox.root / "tests").is_dir() or any(self.sandbox.root.glob("test_*.py")):
            return self.run_command(f"{sys.executable} -m pytest -q")
        return self.run_command(f"{sys.executable} -m compileall -q .")

    def remember(self, key: str, content: str, tags: str = "") -> ToolResult:
        if self.memory_store is None:
            return ToolResult(ok=False, output="Persistent memory store is not configured.")
        self.memory_store.save_memory(key=key, content=content, tags=tags)
        return ToolResult(ok=True, output=f"Saved persistent memory '{key}'.")

    def recall_memory(self, query: str = "", limit: int = 10) -> ToolResult:
        if self.memory_store is None:
            return ToolResult(ok=False, output="Persistent memory store is not configured.")
        items = self.memory_store.search_memories(query=query, limit=limit)
        if not items:
            return ToolResult(ok=True, output="No matching memories found.")
        lines = [f"- [{m['key']}] ({m['tags'] or 'general'}): {m['content']}" for m in items]
        return ToolResult(ok=True, output="\n".join(lines), metadata={"count": len(items)})
