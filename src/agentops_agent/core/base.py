"""Core domain-agnostic interfaces: ToolSpec, BaseToolRegistry, AgentProfile, ProfileRegistry."""

from __future__ import annotations

import importlib
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from .runtime import CoreAgent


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


@dataclass(frozen=True)
class ToolSpec:
    """Declarative specification for registering any tool with Kiwi Core."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., ToolResult]
    read_only: bool = False
    mutating: bool = False
    audit_category: str = "tool_call"

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class BaseToolRegistry:
    """Extensible, domain-agnostic tool registry used by CoreAgent and custom profiles."""

    def __init__(self) -> None:
        self._specs: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._specs[spec.name] = spec

    def unregister(self, name: str) -> None:
        self._specs.pop(name, None)

    def has_tool(self, name: str) -> bool:
        return name in self._specs

    def list_tool_names(self, *, read_only: bool = False) -> list[str]:
        if read_only:
            return [name for name, spec in self._specs.items() if spec.read_only]
        return list(self._specs.keys())

    def is_mutating(self, name: str) -> bool:
        spec = self._specs.get(name)
        return bool(spec and spec.mutating)

    def audit_category(self, name: str) -> str:
        spec = self._specs.get(name)
        return spec.audit_category if spec else "tool_call"

    def get_openai_schemas(self, *, read_only: bool = False) -> list[dict[str, Any]]:
        specs = self._specs.values()
        if read_only:
            specs = [s for s in specs if s.read_only]
        return [s.to_openai_schema() for s in specs]

    def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        read_only: bool = False,
    ) -> ToolResult:
        start = time.perf_counter()
        spec = self._specs.get(name)
        if spec is None:
            return ToolResult(ok=False, output=f"Unknown tool: '{name}'")
        if read_only and not spec.read_only:
            return ToolResult(
                ok=False,
                output=(
                    f"Tool '{name}' is disabled in Plan / Read-Only Mode. "
                    "Use /plan off or /execute to allow mutating tools."
                ),
            )
        try:
            result = spec.handler(**arguments)
        except TypeError as exc:
            result = ToolResult(ok=False, output=f"Invalid arguments for '{name}': {exc}")
        except Exception as exc:  # noqa: BLE001
            result = ToolResult(ok=False, output=f"Tool '{name}' failed: {exc}")

        result.duration_ms = round((time.perf_counter() - start) * 1000, 2)
        return result


DEFAULT_BANNER = r"""
    __ __  ____  _       __  ____
   / //_/ /  _/ | |     / / /  _/
  / ,<    / /   | | /| / /  / /
 / /| | _/ /    | |/ |/ / _/ /
/_/ |_|/___/    |__/|__/ /___/
"""

DEFAULT_PLAN_MODE_INSTRUCTIONS = """
PLAN MODE IS ACTIVE (READ-ONLY):
- You MUST NOT call mutating tools right now.
- Use read-only tools to gather context and produce a clear, structured Markdown plan.
- Wait for user approval or `/execute` before taking mutating actions.
"""


@dataclass
class AgentProfile:
    """Extension contract for building specialized agents on top of Kiwi Core."""

    name: str
    display_name: str
    description: str
    system_prompt: str
    banner: str = DEFAULT_BANNER
    plan_mode_prompt: str = DEFAULT_PLAN_MODE_INSTRUCTIONS
    default_plan_mode: bool = False
    placeholder: str = "Chat with Kiwi... (/ for commands, Tab to autocomplete, Ctrl+X stop)"
    setup_tools: Callable[[CoreAgent], list[ToolSpec]] | None = None
    allowed_core_tools: frozenset[str] | None = None
    slash_commands: dict[str, tuple[str, str, Callable[[CoreAgent, str], str]]] = field(
        default_factory=dict
    )


class ProfileRegistry:
    """Registry for built-in and user-defined AgentProfiles."""

    def __init__(self) -> None:
        self._profiles: dict[str, AgentProfile] = {}

    def register(self, profile: AgentProfile) -> AgentProfile:
        self._profiles[profile.name.lower()] = profile
        return profile

    def get(self, name: str) -> AgentProfile:
        key = name.strip()
        if ":" in key:
            return self.load_from_spec(key)
        low = key.lower()
        if low not in self._profiles:
            avail = ", ".join(sorted(self._profiles)) or "(none)"
            raise KeyError(f"Unknown agent profile '{name}'. Available: {avail} (or module.path:ATTR)")
        return self._profiles[low]

    def list(self) -> list[AgentProfile]:
        return [self._profiles[k] for k in sorted(self._profiles)]

    @staticmethod
    def load_from_spec(spec: str) -> AgentProfile:
        """Dynamically load an AgentProfile from 'package.module:ATTR'."""
        mod_path, attr_name = spec.split(":", 1)
        module = importlib.import_module(mod_path.strip())
        obj = getattr(module, attr_name.strip())
        if callable(obj) and not isinstance(obj, AgentProfile):
            obj = obj()
        if not isinstance(obj, AgentProfile):
            raise TypeError(f"'{spec}' did not resolve to an AgentProfile instance.")
        return obj


# Global default profile registry
PROFILES = ProfileRegistry()


def register_profile(profile: AgentProfile) -> AgentProfile:
    return PROFILES.register(profile)


def get_profile(name: str) -> AgentProfile:
    return PROFILES.get(name)


def list_profiles() -> list[AgentProfile]:
    return PROFILES.list()
