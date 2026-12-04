"""Green-themed Textual TUI for the AgentOps Course Agent."""

from __future__ import annotations

import json
from typing import Any

from rich.markup import escape
from rich.panel import Panel
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Footer, Input, RichLog, Static

from .agent import CodingAgent
from .events import (
    AgentError,
    AgentEvent,
    AssistantMessage,
    StepStarted,
    SystemNotice,
    ToolCallFinished,
    ToolCallStarted,
    UsageUpdated,
)

ASCII_BANNER = r"""
   ___                      __  ____               ______                                ___                      __
  / _ | ___ ____ ___  ___  / /_/ __ \___  ___     / ____/___  __  _________ ___         / _ | ___ ____ ___  ___  / /_
 / __ |/ _ `/ -_) _ \/ _ \/ __/ /_/ / _ \(_-<    / /   / __ \/ / / / ___/ __/ _ \      / __ |/ _ `/ -_) _ \/ _ \/ __/
/_/ |_|\_, /\__/_//_/_//_/\__/\____/ .__/___/   / /___/ /_/ / /_/ / /  (__  )  __/    /_/ |_|\_, /\__/_//_/_//_/\__/
      /___/                       /_/           \____/\____/\__,_/_/  /____/\___/           /___/
"""

HELP_TEXT = """Available slash commands:
  /help                  Show this help message
  /checkpoint [label]    Save conversation + workspace snapshot
  /checkpoints           List saved checkpoints
  /restore <id>          Restore conversation & workspace to a checkpoint
  /sessions              List saved sessions
  /load <session_id>     Resume a previous session
  /memory [query]        Inspect persistent cross-session memories
  /compact               Compact conversation context to save tokens
  /model <name>          Switch LiteLLM model (e.g. openai/gpt-4o, gemini/gemini-2.5-flash)
  /clear                 Start a fresh session
  /quit                  Exit the TUI"""


class AgentOpsTUI(App[None]):
    """Terminal UI for the AgentOps Course Coding Agent."""

    TITLE = "AgentOps Course Agent"
    CSS = """
    Screen {
        background: #061109;
        color: #c6f6d5;
    }

    #banner-box {
        height: auto;
        background: #08190d;
        border: heavy #22c55e;
        padding: 0 1;
        margin: 0 1;
    }

    #banner-art {
        color: #4ade80;
        text-style: bold;
        content-align: center middle;
        width: 100%;
    }

    #banner-meta {
        color: #86efac;
        content-align: center middle;
        width: 100%;
        padding-bottom: 0;
    }

    #main-area {
        height: 1fr;
        margin: 0 1;
    }

    #chat-container {
        width: 2fr;
        height: 100%;
        border: round #16a34a;
        background: #09170d;
        margin-right: 1;
    }

    #trace-container {
        width: 1fr;
        height: 100%;
        border: round #15803d;
        background: #07140b;
    }

    .panel-title {
        background: #14532d;
        color: #dcfce7;
        text-style: bold;
        padding: 0 1;
        height: 1;
    }

    #chat-log {
        height: 1fr;
        background: #09170d;
        color: #d1fae5;
        padding: 0 1;
        scrollbar-color: #22c55e #07140b;
    }

    #trace-log {
        height: 1fr;
        background: #07140b;
        color: #a7f3d0;
        padding: 0 1;
        scrollbar-color: #16a34a #061109;
    }

    #stats-bar {
        height: 1;
        background: #0f2e1a;
        color: #86efac;
        border-top: solid #16a34a;
        padding: 0 2;
        margin: 0 1;
        text-style: bold;
    }

    #prompt-input {
        margin: 0 1 0 1;
        background: #0b1f12;
        color: #ecfdf5;
        border: tall #22c55e;
    }

    #prompt-input:focus {
        border: tall #4ade80;
    }

    Footer {
        background: #0b2213;
        color: #86efac;
    }
    """

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit"),
        Binding("ctrl+k", "quick_checkpoint", "Checkpoint"),
        Binding("ctrl+l", "clear_view", "Clear Log"),
    ]

    def __init__(self, agent: CodingAgent) -> None:
        super().__init__()
        self.agent = agent
        self._busy = False

    def compose(self) -> ComposeResult:
        with Vertical(id="banner-box"):
            yield Static(ASCII_BANNER.strip("\n"), id="banner-art")
            yield Static(self._format_meta_line(), id="banner-meta")

        with Horizontal(id="main-area"):
            with Vertical(id="chat-container"):
                yield Static(" CONVERSATION ", classes="panel-title")
                yield RichLog(id="chat-log", highlight=True, markup=True, wrap=True)
            with Vertical(id="trace-container"):
                yield Static(" STEPS & TOOL CALLS ", classes="panel-title")
                yield RichLog(id="trace-log", highlight=True, markup=True, wrap=True)

        yield Static(self._format_stats_line(), id="stats-bar")
        yield Input(
            placeholder="Ask AgentOps Course Agent to read, write, edit, search, or verify code... (/help)",
            id="prompt-input",
        )
        yield Footer()

    def on_mount(self) -> None:
        self.set_interval(1.0, self._refresh_stats)
        chat = self.query_one("#chat-log", RichLog)
        trace = self.query_one("#trace-log", RichLog)
        chat.write(
            Panel(
                f"[bold #4ade80]Welcome to AgentOps Course Agent![/]\n"
                f"Workspace sandbox: [#86efac]{escape(str(self.agent.workspace_root))}[/]\n"
                f"Model: [#86efac]{escape(self.agent.config.model)}[/]  |  "
                f"Session: [#86efac]{self.agent.session_id}[/]\n"
                f"Type a coding request below or [bold]/help[/] for commands.",
                border_style="#22c55e",
            )
        )
        trace.write("[#68b684]Waiting for agent steps and tool calls...[/]")
        self.query_one("#prompt-input", Input).focus()

    def _format_meta_line(self) -> str:
        return (
            f"AgentOps Course Agent  •  Workspace: {self.agent.workspace_root}  •  "
            f"Model: {self.agent.config.model}  •  Session: {self.agent.session_id}"
        )

    def _format_stats_line(self) -> str:
        state = "RUNNING..." if self._busy else "IDLE"
        ctx = self.agent.context_manager.estimate(self.agent.messages)
        return f"[{state}]  {self.agent.usage.format_compact()}  |  Ctx: ~{ctx:,} tok"

    def _refresh_stats(self) -> None:
        self.query_one("#stats-bar", Static).update(self._format_stats_line())
        self.query_one("#banner-meta", Static).update(self._format_meta_line())

    def action_quick_checkpoint(self) -> None:
        cp_id = self.agent.save_checkpoint(label="hotkey-checkpoint")
        self._write_notice(f"Checkpoint saved: {cp_id}")

    def action_clear_view(self) -> None:
        self.query_one("#chat-log", RichLog).clear()
        self.query_one("#trace-log", RichLog).clear()

    def _write_notice(self, message: str, color: str = "#4ade80") -> None:
        chat = self.query_one("#chat-log", RichLog)
        chat.write(f"[bold {color}]●[/] [{color}]{escape(message)}[/]")

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        prompt = event.value.strip()
        event.input.value = ""
        if not prompt:
            return

        if self._busy:
            self._write_notice("Agent is currently busy. Please wait for the current turn to finish.", "#facc15")
            return

        if prompt.startswith("/"):
            self._handle_slash_command(prompt)
            self._refresh_stats()
            return

        chat = self.query_one("#chat-log", RichLog)
        chat.write(
            Panel(
                Text(prompt, style="#ecfdf5"),
                title="[bold #4ade80]YOU[/]",
                border_style="#16a34a",
            )
        )
        self._busy = True
        self._refresh_stats()
        self._run_agent_turn(prompt)

    @work(thread=True)
    def _run_agent_turn(self, prompt: str) -> None:
        try:
            self.agent.run_turn(prompt, on_event=self._on_agent_event_thread)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self._handle_event, AgentError(str(exc)))
        finally:
            self.call_from_thread(self._finish_turn)

    def _on_agent_event_thread(self, event: AgentEvent) -> None:
        self.call_from_thread(self._handle_event, event)

    def _finish_turn(self) -> None:
        self._busy = False
        self._refresh_stats()

    def _handle_event(self, event: AgentEvent) -> None:
        chat = self.query_one("#chat-log", RichLog)
        trace = self.query_one("#trace-log", RichLog)

        if isinstance(event, StepStarted):
            trace.write(
                f"\n[bold #4ade80]━━ Step {event.step}/{event.max_steps}[/] "
                f"[#68b684](ctx ~{event.context_tokens:,} tok)[/]"
            )

        elif isinstance(event, ToolCallStarted):
            args_preview = json.dumps(event.arguments, ensure_ascii=False)
            if len(args_preview) > 120:
                args_preview = args_preview[:120] + "..."
            trace.write(
                f"  [bold #22c55e]▶ {escape(event.tool_name)}[/]"
                f"[#86efac]({escape(args_preview)})[/]"
            )

        elif isinstance(event, ToolCallFinished):
            icon = "[bold #4ade80]✓[/]" if event.ok else "[bold #f87171]✗[/]"
            first_line = (event.output.splitlines()[0] if event.output else "").strip()
            if len(first_line) > 100:
                first_line = first_line[:100] + "..."
            trace.write(
                f"    {icon} [#a7f3d0]{escape(event.tool_name)}[/] "
                f"[#68b684]({event.duration_ms:.0f} ms)[/] "
                f"{escape(first_line)}"
            )

        elif isinstance(event, AssistantMessage):
            chat.write(
                Panel(
                    Text(event.content, style="#d1fae5"),
                    title=f"[bold #4ade80]AGENTOPS COURSE AGENT (step {event.step})[/]",
                    border_style="#22c55e",
                )
            )

        elif isinstance(event, SystemNotice):
            color = "#facc15" if event.level == "warning" else "#4ade80"
            trace.write(f"  [{color}]ℹ {escape(event.message)}[/]")

        elif isinstance(event, AgentError):
            chat.write(
                Panel(
                    Text(event.message, style="#fecaca"),
                    title="[bold #f87171]ERROR[/]",
                    border_style="#ef4444",
                )
            )
            trace.write(f"  [bold #f87171]✗ {escape(event.message)}[/]")

        elif isinstance(event, UsageUpdated):
            self._refresh_stats()

    def _handle_slash_command(self, raw: str) -> None:
        parts = raw.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
        chat = self.query_one("#chat-log", RichLog)

        if cmd in {"/quit", "/exit"}:
            self.exit()
            return

        if cmd == "/help":
            chat.write(Panel(escape(HELP_TEXT), title="[bold #4ade80]COMMANDS[/]", border_style="#22c55e"))
            return

        if cmd == "/checkpoint":
            cp_id = self.agent.save_checkpoint(label=arg)
            self._write_notice(f"Saved checkpoint '{cp_id}' ({arg or 'manual'}).")
            return

        if cmd == "/checkpoints":
            cps = self.agent.list_checkpoints()
            if not cps:
                self._write_notice("No checkpoints saved yet.")
                return
            lines = [
                f"{c['checkpoint_id']}  |  step {c['step']}  |  {c['label']}  |  {c['created_at']}"
                for c in cps
            ]
            chat.write(Panel(escape("\n".join(lines)), title="[bold #4ade80]CHECKPOINTS[/]", border_style="#22c55e"))
            return

        if cmd == "/restore":
            if not arg:
                self._write_notice("Usage: /restore <checkpoint_id>", "#facc15")
                return
            try:
                meta = self.agent.restore_checkpoint(arg)
                self._write_notice(
                    f"Restored checkpoint '{meta['checkpoint_id']}' "
                    f"(files restored: {meta['files_restored']}, removed: {meta['files_removed']})."
                )
            except KeyError as exc:
                self._write_notice(str(exc), "#f87171")
            return

        if cmd == "/sessions":
            sessions = self.agent.list_sessions()
            if not sessions:
                self._write_notice("No saved sessions yet.")
                return
            lines = [
                f"{s['session_id']}  |  {s['model']}  |  {s['title'] or '(untitled)'}  |  {s['updated_at']}"
                for s in sessions
            ]
            chat.write(Panel(escape("\n".join(lines)), title="[bold #4ade80]SESSIONS[/]", border_style="#22c55e"))
            return

        if cmd == "/load":
            if not arg:
                self._write_notice("Usage: /load <session_id>", "#facc15")
                return
            try:
                data = self.agent.load_session(arg)
                self._write_notice(
                    f"Loaded session '{data['session_id']}' ({len(data['messages'])} messages)."
                )
            except KeyError as exc:
                self._write_notice(str(exc), "#f87171")
            return

        if cmd == "/memory":
            items = self.agent.memory_store.search_memories(query=arg, limit=20)
            if not items:
                self._write_notice("No persistent memories found.")
                return
            lines = [f"- [{m['key']}] ({m['tags'] or 'general'}): {m['content']}" for m in items]
            chat.write(Panel(escape("\n".join(lines)), title="[bold #4ade80]PERSISTENT MEMORY[/]", border_style="#22c55e"))
            return

        if cmd == "/compact":
            note = self.agent.compact_context()
            self._write_notice(note)
            return

        if cmd == "/model":
            if not arg:
                self._write_notice(f"Current model: {self.agent.config.model}")
                return
            self.agent.set_model(arg)
            self._write_notice(f"Switched model to '{arg}'.")
            return

        if cmd == "/clear":
            new_id = self.agent.reset_session()
            self.query_one("#chat-log", RichLog).clear()
            self.query_one("#trace-log", RichLog).clear()
            self._write_notice(f"Started new session '{new_id}'.")
            return

        self._write_notice(f"Unknown command: '{cmd}'. Type /help for available commands.", "#facc15")
