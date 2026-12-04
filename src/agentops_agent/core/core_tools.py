"""Domain-agnostic core tools shared across all Kiwi agent profiles."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from ..browser_use import BrowserComputerController
from ..guardrails import ApprovalRequest
from .base import ToolResult, ToolSpec

if TYPE_CHECKING:
    from .runtime import CoreAgent


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    omitted = len(text) - limit
    return f"{text[:half]}\n\n... [{omitted} characters omitted] ...\n\n{text[-half:]}"


def build_core_tool_specs(agent: CoreAgent) -> list[ToolSpec]:
    """Build all reusable non-coding tools for any agent built on CoreAgent."""
    browser = BrowserComputerController(agent.sandbox)
    max_chars = agent.config.max_command_output_chars

    def remember(key: str, content: str, tags: str = "") -> ToolResult:
        agent.memory_store.save_memory(key=key, content=content, tags=tags)
        return ToolResult(ok=True, output=f"Saved persistent memory '{key}'.")

    def recall_memory(query: str = "", limit: int = 10) -> ToolResult:
        items = agent.memory_store.search_memories(query=query, limit=limit)
        if not items:
            return ToolResult(ok=True, output="No matching memories found.")
        lines = [f"- [{m['key']}] ({m['tags'] or 'general'}): {m['content']}" for m in items]
        return ToolResult(ok=True, output="\n".join(lines), metadata={"count": len(items)})

    def delegate_subagent(
        role: str,
        prompt: str,
        read_only: bool = True,
        max_steps: int = 10,
    ) -> ToolResult:
        return agent.call_subagent(
            role=role,
            prompt=prompt,
            read_only=read_only,
            max_steps=max_steps,
            on_event=agent._active_on_event,
        )

    def load_skill(name: str) -> ToolResult:
        try:
            content = agent.extensions.load_skill(name)
            return ToolResult(ok=True, output=content, metadata={"skill": name})
        except KeyError as exc:
            return ToolResult(ok=False, output=str(exc))

    def mcp_call(
        server: str,
        action: str = "list_tools",
        tool_name: str | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> ToolResult:
        act = action.strip().lower()
        try:
            if act == "list_tools":
                tools = agent.extensions.list_mcp_tools(server)
                return ToolResult(
                    ok=True,
                    output=json.dumps(tools, indent=2),
                    metadata={"server": server, "action": "list_tools", "count": len(tools)},
                )
            if act == "call_tool":
                if not tool_name:
                    return ToolResult(ok=False, output="tool_name is required for mcp_call(action='call_tool').")
                res = agent.extensions.call_mcp_tool(server, tool_name, arguments or {})
                return ToolResult(
                    ok=True,
                    output=_truncate(json.dumps(res, indent=2), max_chars),
                    metadata={"server": server, "tool": tool_name},
                )
            return ToolResult(ok=False, output=f"Unknown mcp_call action '{action}'. Use 'list_tools' or 'call_tool'.")
        except Exception as exc:  # noqa: BLE001
            return ToolResult(ok=False, output=f"MCP call failed: {exc}")

    def web_search(query: str) -> ToolResult:
        if not query.strip():
            return ToolResult(ok=False, output="Search query must not be empty.")
        try:
            resp = agent._search_fn(
                model=agent.config.search_model,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            f"Search the web and provide a concise, factual, up-to-date answer with sources for:\n{query}"
                        ),
                    }
                ],
                tools=[{"googleSearch": {}}],
            )
            msg = resp.choices[0].message
            answer = (getattr(msg, "content", None) or "").strip()

            sources: list[str] = []
            for container in (resp, msg, getattr(msg, "provider_specific_fields", None)):
                if container is None:
                    continue
                gm = getattr(container, "vertex_ai_grounding_metadata", None) or getattr(
                    container, "grounding_metadata", None
                )
                if isinstance(container, dict):
                    gm = container.get("vertex_ai_grounding_metadata") or container.get("grounding_metadata")
                if isinstance(gm, list):
                    for entry in gm:
                        chunks = entry.get("groundingChunks", []) if isinstance(entry, dict) else []
                        for ch in chunks:
                            web = ch.get("web", {}) if isinstance(ch, dict) else {}
                            uri = web.get("uri")
                            title = web.get("title") or uri
                            if uri:
                                sources.append(f"- [{title}]({uri})")
                elif isinstance(gm, dict):
                    for ch in gm.get("groundingChunks", []):
                        web = ch.get("web", {}) if isinstance(ch, dict) else {}
                        uri = web.get("uri")
                        title = web.get("title") or uri
                        if uri:
                            sources.append(f"- [{title}]({uri})")

            output = answer or "(no search summary returned)"
            if sources:
                output += "\n\nSources:\n" + "\n".join(list(dict.fromkeys(sources))[:10])
            return ToolResult(
                ok=True,
                output=_truncate(output, max_chars),
                metadata={"model": agent.config.search_model, "query": query, "sources": len(sources)},
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                ok=False,
                output=f"Gemini web search failed ({agent.config.search_model}): {exc}",
                metadata={"model": agent.config.search_model},
            )

    def browser_use(
        action: str,
        url: str | None = None,
        selector: str | None = None,
        text: str | None = None,
        path: str | None = None,
    ) -> ToolResult:
        ok, output = browser.browser_action(action, url=url, selector=selector, text=text, path=path)
        return ToolResult(ok=ok, output=_truncate(output, max_chars), metadata={"action": action})

    def computer_use(
        action: str,
        x: int | None = None,
        y: int | None = None,
        text: str | None = None,
        path: str | None = None,
    ) -> ToolResult:
        act = action.strip().lower()
        if act in {"click", "type", "key"}:
            if agent.approval_callback is None:
                return ToolResult(
                    ok=False,
                    output=f"Computer-use action '{act}' requires human approval (no approver configured).",
                )
            req = ApprovalRequest(
                command=f"computer_use(action={act}, x={x}, y={y}, text={text!r})",
                reason=f"Desktop computer-use action '{act}' requires explicit human approval.",
                risk_level="high",
            )
            if not agent.approval_callback(req):
                return ToolResult(ok=False, output=f"Computer-use action '{act}' denied by user.")
        ok, output = browser.computer_action(act, x=x, y=y, text=text, path=path)
        return ToolResult(ok=ok, output=output, metadata={"action": act})

    return [
        ToolSpec(
            name="remember",
            description="Save an important fact, preference, or note to persistent cross-session memory.",
            parameters={
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "Short unique identifier for this memory."},
                    "content": {"type": "string", "description": "Fact or note to remember across sessions."},
                    "tags": {"type": "string", "description": "Optional comma-separated tags."},
                },
                "required": ["key", "content"],
            },
            handler=remember,
            read_only=False,
        ),
        ToolSpec(
            name="recall_memory",
            description="Search or list persistent cross-session memories.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Optional search keyword (empty returns recent memories)."},
                    "limit": {"type": "integer", "description": "Maximum memories to return (default 10)."},
                },
                "required": [],
            },
            handler=recall_memory,
            read_only=True,
        ),
        ToolSpec(
            name="delegate_subagent",
            description="Spawn a focused subagent with its own isolated context to handle a delegated prompt.",
            parameters={
                "type": "object",
                "properties": {
                    "role": {"type": "string", "description": "Short role title for the subagent."},
                    "prompt": {"type": "string", "description": "Clear task prompt and expected output."},
                    "read_only": {"type": "boolean", "description": "Restrict subagent to read-only tools (default true)."},
                    "max_steps": {"type": "integer", "description": "Maximum steps for the subagent (default 10)."},
                },
                "required": ["role", "prompt"],
            },
            handler=delegate_subagent,
            read_only=True,
            audit_category="subagent",
        ),
        ToolSpec(
            name="load_skill",
            description="Load the full instructions of an installed Skill (SKILL.md).",
            parameters={
                "type": "object",
                "properties": {"name": {"type": "string", "description": "Name of the installed skill."}},
                "required": ["name"],
            },
            handler=load_skill,
            read_only=True,
        ),
        ToolSpec(
            name="mcp_call",
            description="Interact with an installed MCP stdio server: list its tools or call a specific tool.",
            parameters={
                "type": "object",
                "properties": {
                    "server": {"type": "string", "description": "Installed MCP server name."},
                    "action": {"type": "string", "description": "'list_tools' or 'call_tool'."},
                    "tool_name": {"type": "string", "description": "Tool name (required for 'call_tool')."},
                    "arguments": {"type": "object", "description": "JSON arguments object for the MCP tool."},
                },
                "required": ["server", "action"],
            },
            handler=mcp_call,
            read_only=False,
            audit_category="mcp",
        ),
        ToolSpec(
            name="web_search",
            description="Search the internet using the Gemini Models API (Google Search grounding) through LiteLLM.",
            parameters={
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Internet search query."}},
                "required": ["query"],
            },
            handler=web_search,
            read_only=True,
            audit_category="web_search",
        ),
        ToolSpec(
            name="browser_use",
            description="Control a headless browser (open URL, extract text, click selector, type text, take screenshot).",
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "open | extract | click | type | screenshot"},
                    "url": {"type": "string", "description": "Target http(s) URL."},
                    "selector": {"type": "string", "description": "CSS selector for extract/click/type."},
                    "text": {"type": "string", "description": "Text to type."},
                    "path": {"type": "string", "description": "Workspace relative PNG path for screenshot."},
                },
                "required": ["action"],
            },
            handler=browser_use,
            read_only=True,
            audit_category="browser",
        ),
        ToolSpec(
            name="computer_use",
            description="Capture desktop screenshots or perform human-approved computer-use actions (click, type, key).",
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "screenshot | click | type | key"},
                    "x": {"type": "integer", "description": "Screen X coordinate for click."},
                    "y": {"type": "integer", "description": "Screen Y coordinate for click."},
                    "text": {"type": "string", "description": "Text or key to send."},
                    "path": {"type": "string", "description": "Workspace relative PNG path for screenshot."},
                },
                "required": ["action"],
            },
            handler=computer_use,
            read_only=False,
            audit_category="browser",
        ),
    ]
