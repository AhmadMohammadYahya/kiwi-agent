"""Workspace sandboxing utilities to confine all agent file operations."""

from __future__ import annotations

from pathlib import Path


class SandboxViolationError(PermissionError):
    """Raised when an operation attempts to escape the configured workspace."""


DEFAULT_IGNORED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        ".agentops",
        ".kiwi",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        "dist",
        "build",
    }
)


class WorkspaceSandbox:
    """Enforces strict path confinement to a single workspace directory."""

    def __init__(
        self,
        workspace: str | Path,
        *,
        protected_dirs: frozenset[str] = frozenset({".agentops", ".kiwi"}),
        ignored_dirs: frozenset[str] = DEFAULT_IGNORED_DIRS,
    ) -> None:
        self.root: Path = Path(workspace).expanduser().resolve()
        if not self.root.exists():
            raise FileNotFoundError(f"Workspace directory does not exist: {self.root}")
        if not self.root.is_dir():
            raise NotADirectoryError(f"Workspace path is not a directory: {self.root}")
        self.protected_dirs = protected_dirs
        self.ignored_dirs = ignored_dirs

    def resolve_path(
        self,
        target: str | Path,
        *,
        must_exist: bool = False,
        allow_protected: bool = False,
    ) -> Path:
        """Resolve a path and verify it stays strictly within the workspace root."""
        if not str(target).strip():
            raise SandboxViolationError("Empty path is not allowed.")

        raw = Path(target)
        candidate = raw if raw.is_absolute() else (self.root / raw)

        try:
            resolved = candidate.resolve(strict=False)
        except OSError as exc:
            raise SandboxViolationError(f"Unable to resolve path '{target}': {exc}") from exc

        if not resolved.is_relative_to(self.root):
            raise SandboxViolationError(
                f"Access denied: '{target}' resolves outside workspace '{self.root}'."
            )

        # Verify no protected internal directory is being accessed unless explicitly allowed.
        if not allow_protected and resolved != self.root:
            rel_parts = resolved.relative_to(self.root).parts
            if rel_parts and rel_parts[0] in self.protected_dirs:
                raise SandboxViolationError(
                    f"Access denied: '{rel_parts[0]}' is a protected internal directory."
                )

        if must_exist and not resolved.exists():
            raise FileNotFoundError(f"Path not found in workspace: '{self.rel_path(resolved)}'")

        return resolved

    def rel_path(self, path: Path) -> str:
        """Return a clean POSIX path relative to the workspace root."""
        resolved = path.resolve(strict=False)
        if resolved == self.root:
            return "."
        return resolved.relative_to(self.root).as_posix()

    def is_ignored(self, path: Path) -> bool:
        """Return True if any component of the path relative to root is ignored."""
        try:
            rel = path.resolve(strict=False).relative_to(self.root)
        except ValueError:
            return True
        return any(part in self.ignored_dirs for part in rel.parts)
