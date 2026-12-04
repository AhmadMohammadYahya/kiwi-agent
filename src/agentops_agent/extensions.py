"""AGENTS.md loader, Skills installer/registry, and MCP stdio server manager."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SkillInfo:
    name: str
    description: str
    path: Path


@dataclass(frozen=True)
class MCPServerConfig:
    name: str
    command: str
    args: list[str]
    env: dict[str, str]
    description: str = ""


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Parse simple YAML frontmatter (key: value) from a SKILL.md file."""
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.DOTALL)
    if not match:
        return {}, text
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, match.group(2)


class ExtensionManager:
    """Manages AGENTS.md rules, installed Skills, and MCP stdio servers for Kiwi."""

    MAX_AGENTS_MD_BYTES = 24_000

    def __init__(self, workspace_root: Path, state_dir: Path) -> None:
        self.workspace_root = workspace_root.resolve()
        self.state_dir = state_dir.resolve()
        self.skills_dir = self.state_dir / "skills"
        self.mcp_config_path = self.state_dir / "mcp.json"

    # ------------------------------------------------------------------
    # AGENTS.md / GEMINI.md loader
    # ------------------------------------------------------------------

    def load_agents_md(self) -> str:
        """Load AGENTS.md (and optional GEMINI.md) instructions from the workspace."""
        sections: list[str] = []
        for filename in ("AGENTS.md", "GEMINI.md"):
            candidate = self.workspace_root / filename
            if candidate.is_file():
                try:
                    raw = candidate.read_bytes()[: self.MAX_AGENTS_MD_BYTES]
                    text = raw.decode("utf-8", errors="replace").strip()
                    if text:
                        sections.append(f"## Workspace Instructions ({filename})\n{text}")
                except OSError:
                    continue
        return "\n\n".join(sections)

    # ------------------------------------------------------------------
    # Skills management (.kiwi/skills/<name>/SKILL.md)
    # ------------------------------------------------------------------

    def install_skill(self, name: str, source: str | Path) -> SkillInfo:
        """Install a skill from a local file/directory or raw Markdown text."""
        clean_name = re.sub(r"[^a-zA-Z0-9_-]", "-", name.strip()).strip("-")
        if not clean_name:
            raise ValueError("Skill name must not be empty.")

        dest_dir = self.skills_dir / clean_name
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = dest_dir / "SKILL.md"

        src_path = Path(str(source)).expanduser()
        if src_path.exists():
            if src_path.is_dir():
                skill_md = src_path / "SKILL.md"
                if not skill_md.is_file():
                    raise FileNotFoundError(f"Directory '{src_path}' does not contain a SKILL.md file.")
                shutil.copytree(src_path, dest_dir, dirs_exist_ok=True)
            else:
                shutil.copy2(src_path, dest_file)
        else:
            # Treat as inline markdown instructions
            content = str(source).strip()
            if not content.startswith("---"):
                content = f"---\nname: {clean_name}\ndescription: Custom installed skill {clean_name}\n---\n\n{content}\n"
            dest_file.write_text(content, encoding="utf-8")

        meta, _ = _parse_frontmatter(dest_file.read_text(encoding="utf-8", errors="replace"))
        return SkillInfo(
            name=meta.get("name", clean_name),
            description=meta.get("description", f"Skill '{clean_name}'"),
            path=dest_file,
        )

    def remove_skill(self, name: str) -> bool:
        target = self.skills_dir / name.strip()
        if target.exists() and target.is_dir():
            shutil.rmtree(target)
            return True
        return False

    def list_skills(self) -> list[SkillInfo]:
        """Discover installed skills in .kiwi/skills and workspace .agents/skills."""
        found: dict[str, SkillInfo] = {}
        search_roots = [
            self.skills_dir,
            self.workspace_root / ".agents" / "skills",
        ]
        for root in search_roots:
            if not root.is_dir():
                continue
            for skill_md in sorted(root.glob("*/SKILL.md")):
                folder_name = skill_md.parent.name
                try:
                    text = skill_md.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                meta, _ = _parse_frontmatter(text)
                skill_name = meta.get("name", folder_name)
                found[skill_name] = SkillInfo(
                    name=skill_name,
                    description=meta.get("description", f"Skill '{skill_name}'"),
                    path=skill_md,
                )
        return sorted(found.values(), key=lambda s: s.name)

    def load_skill(self, name: str) -> str:
        """Read the full SKILL.md content for a named skill."""
        target = name.strip().lower()
        for skill in self.list_skills():
            if skill.name.lower() == target or skill.path.parent.name.lower() == target:
                return skill.path.read_text(encoding="utf-8", errors="replace")
        raise KeyError(f"Skill '{name}' not found.")

    def format_skills_for_prompt(self) -> str:
        skills = self.list_skills()
        if not skills:
            return ""
        lines = [f"- `{s.name}`: {s.description}" for s in skills]
        return (
            "Installed Skills (call `load_skill` with the skill name when relevant):\n"
            + "\n".join(lines)
        )

    # ------------------------------------------------------------------
    # MCP server registry & stdio JSON-RPC 2.0 client
    # ------------------------------------------------------------------

    def _read_mcp_file(self) -> dict[str, Any]:
        if not self.mcp_config_path.is_file():
            return {"mcpServers": {}}
        try:
            data = json.loads(self.mcp_config_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("mcpServers"), dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"mcpServers": {}}

    def _write_mcp_file(self, data: dict[str, Any]) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.mcp_config_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def install_mcp(
        self,
        name: str,
        command: str,
        args: list[str] | None = None,
        env: dict[str, str] | None = None,
        description: str = "",
    ) -> MCPServerConfig:
        clean_name = name.strip()
        if not clean_name or not command.strip():
            raise ValueError("MCP server name and command are required.")
        data = self._read_mcp_file()
        data["mcpServers"][clean_name] = {
            "command": command.strip(),
            "args": list(args or []),
            "env": dict(env or {}),
            "description": description.strip(),
        }
        self._write_mcp_file(data)
        return MCPServerConfig(
            name=clean_name,
            command=command.strip(),
            args=list(args or []),
            env=dict(env or {}),
            description=description.strip(),
        )

    def remove_mcp(self, name: str) -> bool:
        data = self._read_mcp_file()
        if name in data["mcpServers"]:
            del data["mcpServers"][name]
            self._write_mcp_file(data)
            return True
        return False

    def list_mcps(self) -> list[MCPServerConfig]:
        data = self._read_mcp_file()
        out: list[MCPServerConfig] = []
        for name, cfg in sorted(data["mcpServers"].items()):
            out.append(
                MCPServerConfig(
                    name=name,
                    command=str(cfg.get("command", "")),
                    args=list(cfg.get("args") or []),
                    env=dict(cfg.get("env") or {}),
                    description=str(cfg.get("description", "")),
                )
            )
        return out

    def format_mcps_for_prompt(self) -> str:
        mcps = self.list_mcps()
        if not mcps:
            return ""
        lines = [
            f"- `{m.name}` (`{m.command} {' '.join(m.args)}`.strip()): {m.description or 'MCP server'}"
            for m in mcps
        ]
        return (
            "Installed MCP Servers (use `mcp_call` to list tools or invoke a tool on a server):\n"
            + "\n".join(lines)
        )

    def _mcp_rpc(
        self,
        server_name: str,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: int = 15,
    ) -> dict[str, Any]:
        """Run a lightweight JSON-RPC 2.0 stdio request against an installed MCP server."""
        servers = {m.name: m for m in self.list_mcps()}
        if server_name not in servers:
            raise KeyError(f"MCP server '{server_name}' is not installed.")
        cfg = servers[server_name]

        env = os.environ.copy()
        env.update(cfg.env)

        init_req = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "kiwi", "version": "0.2.0"},
                },
            }
        )
        init_notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        call_req = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": method,
                "params": params or {},
            }
        )
        payload = f"{init_req}\n{init_notif}\n{call_req}\n"

        proc = subprocess.run(
            [cfg.command, *cfg.args],
            input=payload,
            cwd=str(self.workspace_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

        # Parse JSON-RPC responses line by line and find id == 2
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("id") == 2:
                if "error" in msg:
                    raise RuntimeError(f"MCP error: {msg['error']}")
                return msg.get("result", {})

        stderr_preview = (proc.stderr or "").strip()[:300]
        raise RuntimeError(
            f"MCP server '{server_name}' did not return a JSON-RPC response (exit={proc.returncode}). {stderr_preview}"
        )

    def list_mcp_tools(self, server_name: str, timeout: int = 10) -> list[dict[str, Any]]:
        result = self._mcp_rpc(server_name, "tools/list", {}, timeout=timeout)
        return list(result.get("tools", []))

    def call_mcp_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        timeout: int = 15,
    ) -> dict[str, Any]:
        return self._mcp_rpc(
            server_name,
            "tools/call",
            {"name": tool_name, "arguments": arguments or {}},
            timeout=timeout,
        )
