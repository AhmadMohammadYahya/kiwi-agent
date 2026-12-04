"""Dark charcoal + green-accented Textual TUI for the AgentOps Course Agent."""

from __future__ import annotations

import json
import threading

from rich.markup import escape
from rich.panel import Panel
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Input, RichLog, Static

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
from .guardrails import ApprovalRequest

ASCII_BANNER = r"""
   ___                      __  ____               ______                                ___                      __
  / _ | ___ ____ ___  ___  / /_/ __ \___  ___     / ____/___  __  _________ ___         / _ | ___ ____ ___  ___  / /_
 / __ |/ _ `/ -_) _ \/ _ \/ __/ /_/ / _ \(_-<    / /   / __ \/ / / / ___/ __/ _ \      / __ |/ _ `/ -_) _ \/ _ \/ __/
/_/ |_|\_, /\__/_//_/_//_/\__/\____/ .__/___/   / /___/ /_/ / /_/ / /  (__  )  __/    /_/ |_|\_, /\__/_//_/_//_/\__/
      /___/                       /_/           \____/\____/\__,_/_/  /____/\___/           /___/
"""

HELP_TEXT = """Available slash commands:
  /help                  Show this help message
  /stop                  Gracefully stop a long-running agent turn (or press Ctrl+X)
  /max-steps <N|auto>    Set per-turn step cap, or 'auto' for dynamic unlimited steps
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


class ApprovalModal(ModalScreen[bool]):
    """Modal dialog requesting human approval before running a guarded command."""

    CSS = """
    ApprovalModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.72);
    }

    #approval-dialog {
        width: 78;
        max-width: 92%;
        height: auto;
        background: #161b22;
        border: heavy #22c55e;
        padding: 1 2;
    }

    #approval-title {
        color: #facc15;
        text-style: bold;
        padding-bottom: 1;
    }

    #approval-reason {
        color: #c9d1d9;
        padding-bottom: 1;
    }

    #approval-command {
        background: #0d1117;
        color: #4ade80;
        border: round #30363d;
        padding: 1;
        margin-bottom: 1;
    }

    #approval-buttons {
        height: auto;
        align: right middle;
        padding-top: 1;
    }

    #approval-buttons Button {
        margin-left: 1;
    }
    """

    BINDINGS = [
        Binding("y", "approve", "Approve"),
        Binding("n", "deny", "Deny"),
        Binding("escape", "deny", "Deny"),
    ]

    def __init__(self, request: ApprovalRequest) -> None:
        super().__init__()
        self.request = request

    def compose(self) -> ComposeResult:
        with Vertical(id="approval-dialog"):
            yield Static(
                f"⚠  HUMAN APPROVAL REQUIRED  [risk: {self.request.risk_level.upper()}]",
                id="approval-title",
            )
            yield Static(self.request.reason, id="approval-reason")
            yield Static(self.request.command, id="approval-command")
            with Horizontal(id="approval-buttons"):
                yield Button("Deny (N)", variant="error", id="btn-deny")
                yield Button("Approve (Y)", variant="success", id="btn-approve")

    def action_approve(self) -> None:
        self.dismiss(True)

    def action_deny(self) -> None:
        self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "btn-approve")


class AgentOpsTUI(App[None]):
    """Terminal UI for the AgentOps Course Coding Agent."""

    TITLE = "AgentOps Course Agent"
    CSS = """
    Screen {
        background: #0d1117;
        color: #e6edf3;
    }

    #banner-box {
        height: auto;
        background: #11161c;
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
        color: #8b949e;
        content-align: center middle;
        width: 100%;
        padding-bottom: 0;
    }

    #chat-container {
        height: 1fr;
        margin: 0 1;
        border: round #2ea043;
        background: #0d1117;
    }

    .panel-title {
        background: #161b22;
        color: #4ade80;
        text-style: bold;
        padding: 0 1;
        height: 1;
    }

    #chat-log {
        height: 1fr;
        background: #0d1117;
        color: #e6edf3;
        padding: 0 1;
        scrollbar-color: #22c55e #161b22;
    }

    #stats-bar {
        height: 1;
        background: #161b22;
        color: #86efac;
        border-top: solid #2ea043;
        padding: 0 2;
        margin: 0 1;
        text-style: bold;
    }

    #prompt-input {
        margin: 0 1 0 1;
        background: #161b22;
        color: #f0f6fc;
        border: tall #2ea043;
    }

    #prompt-input:focus {
        border: tall #4ade80;
    }

    Footer {
        background: #161b22;
        color: #8b949e;
    }
    """

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit"),
        Binding("ctrl+x", "stop_run", "Stop Run"),
        Binding("ctrl+k", "quick_checkpoint", "Checkpoint"),
        Binding("ctrl+l", "clear_view", "Clear Log"),
    ]

    def __init__(self, agent: CodingAgent) -> None:
        super().__init__()
        self.agent = agent
        self._busy = False
        self.agent.set_approval_callback(self._request_human_approval_from_thread)

    def compose(self) -> ComposeResult:
        with Vertical(id="banner-box"):
            yield Static(ASCII_BANNER.strip("\n"), id="banner-art")
            yield Static(self._format_meta_line(), id="banner-meta")

        with Vertical(id="chat-container"):
            yield Static(" CONVERSATION • STEPS & TOOL CALLS ", classes="panel-title")
            yield RichLog(id="chat-log", highlight=True, markup=True, wrap=True)

        yield Static(self._format_stats_line(), id="stats-bar")
        yield Input(
            placeholder="Chat with AgentOps Course Agent... (/help, Ctrl+X to stop a run)",
            id="prompt-input",
        )
        yield Footer()

    def on_mount(self) -> None:
        self.set_interval(1.0, self._refresh_stats)
        chat = self.query_one("#chat-log", RichLog)
        steps_mode = "dynamic" if self.agent.config.max_steps <= 0 else f"max {self.agent.config.max_steps}"
        chat.write(
            Panel(
                f"[bold #4ade80]Welcome to AgentOps Course Agent![/]\n"
                f"Workspace sandbox: [#c9d1d9]{escape(str(self.agent.workspace_root))}[/]\n"
                f"Model: [#86efac]{escape(self.agent.config.model)}[/]  |  "
                f"Steps: [#86efac]{steps_mode}[/]  |  "
                f"Session: [#8b949e]{self.agent.session_id}[/]\n"
                f"Type a message below or [bold #4ade80]/help[/] for commands.",
                border_style="#2ea043",
            )
        )
        self.query_one("#prompt-input", Input).focus()

    def _format_meta_line(self) -> str:
        steps_mode = "dynamic" if self.agent.config.max_steps <= 0 else str(self.agent.config.max_steps)
        return (
            f"AgentOps Course Agent  •  Workspace: {self.agent.workspace_root}  •  "
            f"Model: {self.agent.config.model}  •  Steps: {steps_mode}  •  Session: {self.agent.session_id}"
        )

    def _format_stats_line(self) -> str:
        state = "RUNNING (Ctrl+X to stop)" if self._busy else "IDLE"
        ctx = self.agent.context_manager.estimate(self.agent.messages)
        return f"[{state}]  {self.agent.usage.format_compact()}  |  Ctx: ~{ctx:,} tok"

    def _refresh_stats(self) -> None:
        self.query_one("#stats-bar", Static).update(self._format_stats_line())
        self.query_one("#banner-meta", Static).update(self._format_meta_line())

    # ------------------------------------------------------------------
    # Human-in-the-loop approval bridge (worker thread -> UI modal)
    # ------------------------------------------------------------------

    def _request_human_approval_from_thread(self, request: ApprovalRequest) -> bool:
        done = threading.Event()
        result_box = {"approved": False}

        def _open_modal() -> None:
            chat = self.query_one("#chat-log", RichLog)
            chat.write(
                f"  [bold #facc15]⚠ Approval requested:[/] [#c9d1d9]{escape(request.command)}[/]"
            )

            def _on_dismiss(approved: bool | None) -> None:
                is_ok = bool(approved)
                result_box["approved"] = is_ok
                status_text = "[bold #4ade80]✓ Approved by user[/]" if is_ok else "[bold #f87171]✗ Denied by user[/]"
                chat.write(f"    {status_text}")
                done.set()

            self.push_screen(ApprovalModal(request), _on_dismiss)

        self.call_from_thread(_open_modal)
        done.wait()
        return result_box["approved"]

    def action_stop_run(self) -> None:
        if self._busy:
            self.agent.request_stop()
            self._write_notice("Stop requested — finishing current tool call and pausing...", "#facc15")
        else:
            self._write_notice("No active run to stop.", "#8b949e")

    def action_quick_checkpoint(self) -> None:
        cp_id = self.agent.save_checkpoint(label="hotkey-checkpoint")
        self._write_notice(f"Checkpoint saved: {cp_id}")

    def action_clear_view(self) -> None:
        self.query_one("#chat-log", RichLog).clear()

    def _write_notice(self, message: str, color: str = "#4ade80") -> None:
        chat = self.query_one("#chat-log", RichLog)
        chat.write(f"[bold {color}]●[/] [{color}]{escape(message)}[/]")

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        prompt = event.value.strip()
        event.input.value = ""
        if not prompt:
            return

        if prompt.lower() == "/stop":
            self.action_stop_run()
            return

        if self._busy:
            self._write_notice("Agent is currently working. Press Ctrl+X or type /stop to interrupt.", "#facc15")
            return

        if prompt.startswith("/"):
            self._handle_slash_command(prompt)
            self._refresh_stats()
            return

        chat = self.query_one("#chat-log", RichLog)
        chat.write(
            Panel(
                Text(prompt, style="#f0f6fc"),
                title="[bold #4ade80]YOU[/]",
                border_style="#30363d",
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

        if isinstance(event, StepStarted):
            step_label = (
                f"Step {event.step}/{event.max_steps}"
                if event.max_steps > 0
                else f"Step {event.step}"
            )
            chat.write(
                f"[#30363d]──[/] [bold #4ade80]{step_label}[/] "
                f"[#8b949e]• ctx ~{event.context_tokens:,} tok[/] [#30363d]──[/]"
            )

        elif isinstance(event, ToolCallStarted):
            args_preview = json.dumps(event.arguments, ensure_ascii=False)
            if len(args_preview) > 140:
                args_preview = args_preview[:140] + "..."
            chat.write(
                f"  [bold #22c55e]▶ {escape(event.tool_name)}[/]"
                f"[#8b949e]({escape(args_preview)})[/]"
            )

        elif isinstance(event, ToolCallFinished):
            icon = "[bold #4ade80]✓[/]" if event.ok else "[bold #f87171]✗[/]"
            first_line = (event.output.splitlines()[0] if event.output else "").strip()
            if len(first_line) > 120:
                first_line = first_line[:120] + "..."
            chat.write(
                f"    {icon} [#c9d1d9]{escape(event.tool_name)}[/] "
                f"[#8b949e]({event.duration_ms:.0f} ms)[/] "
                f"[#86efac]{escape(first_line)}[/]"
            )

        elif isinstance(event, AssistantMessage):
            if event.is_final:
                chat.write(
                    Panel(
                        Text(event.content, style="#e6edf3"),
                        title=f"[bold #4ade80]AGENTOPS COURSE AGENT[/] [#8b949e](step {event.step})[/]",
                        border_style="#2ea043",
                    )
                )
            else:
                chat.write(
                    f"[bold #4ade80]AgentOps:[/] [#e6edf3]{escape(event.content.strip())}[/]"
                )

        elif isinstance(event, SystemNotice):
            color = "#facc15" if event.level == "warning" else "#4ade80"
            chat.write(f"  [{color}]ℹ {escape(event.message)}[/]")

        elif isinstance(event, AgentError):
            chat.write(
                Panel(
                    Text(event.message, style="#fecaca"),
                    title="[bold #f87171]ERROR[/]",
                    border_style="#ef4444",
                )
            )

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
            chat.write(Panel(escape(HELP_TEXT), title="[bold #4ade80]COMMANDS[/]", border_style="#2ea043"))
            return

        if cmd == "/max-steps":
            if not arg:
                mode = "auto (unlimited dynamic)" if self.agent.config.max_steps <= 0 else str(self.agent.config.max_steps)
                self._write_notice(f"Current max steps: {mode}")
                return
            if arg.lower() in {"auto", "0", "unlimited", "none"}:
                self.agent.config.max_steps = 0
                self._write_notice("Step limit set to dynamic (unlimited).")
                return
            try:
                val = int(arg)
                if val < 0:
                    raise ValueError
                self.agent.config.max_steps = val
                self._write_notice(f"Max steps per turn set to {val}.")
            except ValueError:
                self._write_notice("Usage: /max-steps <positive-integer|auto>", "#facc15")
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
            chat.write(Panel(escape("\n".join(lines)), title="[bold #4ade80]CHECKPOINTS[/]", border_style="#2ea043"))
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
            chat.write(Panel(escape("\n".join(lines)), title="[bold #4ade80]SESSIONS[/]", border_style="#2ea043"))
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
            chat.write(Panel(escape("\n".join(lines)), title="[bold #4ade80]PERSISTENT MEMORY[/]", border_style="#2ea043"))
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
            self._write_notice(f"Started new session '{new_id}'.")
            return

        self._write_notice(f"Unknown command: '{cmd}'. Type /help for available commands.", "#facc15")
