"""Dark charcoal + green-accented Textual TUI for the AgentOps Course Agent."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass

from rich.markup import escape
from rich.panel import Panel
from rich.text import Text
from textual import events, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.suggester import Suggester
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

SPINNER_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")

# (command, usage, description, takes_arg)
SLASH_COMMANDS: list[tuple[str, str, str, bool]] = [
    ("/help", "/help", "Show available commands", False),
    ("/stop", "/stop", "Stop the current run (Ctrl+X)", False),
    ("/continue", "/continue", "Continue an interrupted or errored turn", False),
    ("/resume", "/resume [session_id]", "Resume latest or specified session", False),
    ("/sessions", "/sessions", "List saved sessions", False),
    ("/load", "/load <session_id>", "Load a session and replay history", True),
    ("/max-steps", "/max-steps <N|auto>", "Set per-turn step cap or dynamic", True),
    ("/checkpoint", "/checkpoint [label]", "Save conversation + workspace snapshot", True),
    ("/checkpoints", "/checkpoints", "List saved checkpoints", False),
    ("/restore", "/restore <id>", "Restore a saved checkpoint", True),
    ("/memory", "/memory [query]", "Inspect persistent memories", False),
    ("/compact", "/compact", "Compact conversation context", False),
    ("/model", "/model <name>", "Switch LiteLLM model", True),
    ("/clear", "/clear", "Start a fresh session", False),
    ("/quit", "/quit", "Exit the TUI", False),
]

HELP_TEXT = "Available slash commands:\n" + "\n".join(
    f"  {usage:<22} {desc}" for _, usage, desc, _ in SLASH_COMMANDS
)


class SlashCommandSuggester(Suggester):
    """Inline ghost-text suggester for slash commands and dynamic IDs."""

    def __init__(self, agent: CodingAgent) -> None:
        super().__init__(use_cache=False, case_sensitive=False)
        self.agent = agent

    async def get_suggestion(self, value: str) -> str | None:
        if not value.startswith("/"):
            return None

        # Complete command name
        if " " not in value:
            low = value.lower()
            for cmd, _, _, _ in SLASH_COMMANDS:
                if cmd.startswith(low) and cmd != low:
                    return cmd
            return None

        # Complete dynamic arguments for /restore, /load, /resume, /max-steps
        parts = value.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd == "/max-steps" and "auto".startswith(arg.lower()) and arg.lower() != "auto":
            return "/max-steps auto"

        if cmd == "/restore":
            for cp in self.agent.list_checkpoints():
                cid = cp["checkpoint_id"]
                if cid.startswith(arg) and cid != arg:
                    return f"/restore {cid}"

        if cmd in {"/load", "/resume"}:
            for sess in self.agent.list_sessions():
                sid = sess["session_id"]
                if sid.startswith(arg) and sid != arg:
                    return f"{cmd} {sid}"

        return None


@dataclass
class _StepTrackerItem:
    step: int
    status: str  # running | done | error
    detail: str
    started_at: float
    ended_at: float | None = None

    def elapsed_s(self) -> float:
        end = self.ended_at if self.ended_at is not None else time.monotonic()
        return max(0.0, end - self.started_at)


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

    #main-area {
        height: 1fr;
        margin: 0 1;
    }

    #chat-container {
        width: 1fr;
        height: 100%;
        border: round #2ea043;
        background: #0d1117;
        margin-right: 1;
    }

    #step-sidebar {
        width: 30;
        height: 100%;
        border: round #30363d;
        background: #11161c;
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
        padding: 1 2;
        scrollbar-color: #22c55e #161b22;
    }

    #step-status-body {
        height: 1fr;
        background: #11161c;
        color: #c9d1d9;
        padding: 1 1;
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

    #slash-menu {
        display: none;
        height: auto;
        max-height: 9;
        margin: 0 1;
        padding: 0 2;
        background: #11161c;
        border: round #2ea043;
        color: #c9d1d9;
    }

    #slash-menu.visible {
        display: block;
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

    def __init__(self, agent: CodingAgent, *, resumed: bool = False) -> None:
        super().__init__()
        self.agent = agent
        self._resumed_on_start = resumed
        self._busy = False
        self._spinner_idx = 0
        self._step_items: list[_StepTrackerItem] = []
        self._ac_matches: list[tuple[str, str, str, bool]] = []
        self._ac_index: int = 0
        self.agent.set_approval_callback(self._request_human_approval_from_thread)

    def compose(self) -> ComposeResult:
        with Vertical(id="banner-box"):
            yield Static(ASCII_BANNER.strip("\n"), id="banner-art")
            yield Static(self._format_meta_line(), id="banner-meta")

        with Horizontal(id="main-area"):
            with Vertical(id="chat-container"):
                yield Static(" CONVERSATION • STEPS & TOOL CALLS ", classes="panel-title")
                yield RichLog(id="chat-log", highlight=True, markup=True, wrap=True)
            with Vertical(id="step-sidebar"):
                yield Static(" LIVE STEPS ", classes="panel-title")
                yield Static("", id="step-status-body")

        yield Static(self._format_stats_line(), id="stats-bar")
        yield Static("", id="slash-menu")
        yield Input(
            placeholder="Chat with AgentOps Course Agent... (/ for commands, Tab to autocomplete, Ctrl+X stop)",
            suggester=SlashCommandSuggester(self.agent),
            id="prompt-input",
        )
        yield Footer()

    def on_mount(self) -> None:
        self.set_interval(1.0, self._refresh_stats)
        self.set_interval(0.12, self._tick_spinner)
        chat = self.query_one("#chat-log", RichLog)
        steps_mode = "dynamic" if self.agent.config.max_steps <= 0 else f"max {self.agent.config.max_steps}"
        chat.write(
            Panel(
                f"[bold #4ade80]Welcome to AgentOps Course Agent![/]\n\n"
                f"Workspace: [#c9d1d9]{escape(str(self.agent.workspace_root))}[/]\n"
                f"Model: [#86efac]{escape(self.agent.config.model)}[/]  |  "
                f"Steps: [#86efac]{steps_mode}[/]  |  "
                f"Session: [#8b949e]{self.agent.session_id}[/]\n\n"
                f"Type a message below, [bold #4ade80]/resume[/] to reload your last session, or [bold #4ade80]/help[/].",
                border_style="#2ea043",
                padding=(1, 2),
            )
        )
        chat.write("")

        if self._resumed_on_start and len(self.agent.messages) > 1:
            self._replay_session_history()

        self._render_step_sidebar()
        self.query_one("#prompt-input", Input).focus()

    def _format_meta_line(self) -> str:
        steps_mode = "dynamic" if self.agent.config.max_steps <= 0 else str(self.agent.config.max_steps)
        return (
            f"AgentOps Course Agent  •  Workspace: {self.agent.workspace_root}  •  "
            f"Model: {self.agent.config.model}  •  Steps: {steps_mode}  •  "
            f"Session: {self.agent.session_id} ({self.agent.session_status})"
        )

    def _format_stats_line(self) -> str:
        state = "RUNNING (Ctrl+X to stop)" if self._busy else "IDLE"
        ctx = self.agent.context_manager.estimate(self.agent.messages)
        return f"[{state}]  {self.agent.usage.format_compact()}  |  Ctx: ~{ctx:,} tok"

    def _refresh_stats(self) -> None:
        self.query_one("#stats-bar", Static).update(self._format_stats_line())
        self.query_one("#banner-meta", Static).update(self._format_meta_line())

    def _tick_spinner(self) -> None:
        if self._busy:
            self._spinner_idx = (self._spinner_idx + 1) % len(SPINNER_FRAMES)
            self._render_step_sidebar()

    def _render_step_sidebar(self) -> None:
        widget = self.query_one("#step-status-body", Static)
        spinner = SPINNER_FRAMES[self._spinner_idx]
        lines: list[str] = []

        if self._busy:
            lines.append(f"[bold #4ade80]{spinner} Working...[/]")
        else:
            lines.append("[bold #8b949e]● Idle[/]")

        lines.append(f"[#8b949e]Status: {self.agent.session_status}[/]")
        lines.append("")

        if not self._step_items:
            lines.append("[#8b949e]No steps yet.[/]")
        else:
            # Show the most recent 14 steps in the sidebar
            for item in self._step_items[-14:]:
                elapsed = f"{item.elapsed_s():.1f}s"
                if item.status == "running":
                    icon = f"[bold #4ade80]{spinner}[/]"
                    label_style = "bold #e6edf3"
                elif item.status == "error":
                    icon = "[bold #f87171]✗[/]"
                    label_style = "#f87171"
                else:
                    icon = "[bold #22c55e]✓[/]"
                    label_style = "#8b949e"

                detail = item.detail[:18] + "…" if len(item.detail) > 19 else item.detail
                lines.append(f"{icon} [{label_style}]Step {item.step}[/] [#8b949e]({elapsed})[/]")
                lines.append(f"   [#86efac]{escape(detail)}[/]")
                lines.append("")

        widget.update("\n".join(lines))

    def _replay_session_history(self) -> None:
        """Render loaded session messages into the conversation log with clean spacing."""
        chat = self.query_one("#chat-log", RichLog)
        chat.write(
            f"[bold #4ade80]● Resumed session {escape(self.agent.session_id)}[/] "
            f"[#8b949e](status: {escape(self.agent.session_status)}, steps: {self.agent.step_count})[/]"
        )
        chat.write("")

        for msg in self.agent.messages:
            role = msg.get("role")
            content = str(msg.get("content") or "").strip()
            if role == "system":
                continue
            if role == "user":
                chat.write(
                    Panel(
                        Text(content, style="#f0f6fc"),
                        title="[bold #4ade80]YOU[/]",
                        border_style="#30363d",
                        padding=(1, 2),
                    )
                )
                chat.write("")
            elif role == "assistant":
                tcs = msg.get("tool_calls") or []
                if tcs:
                    if content:
                        chat.write(f"[bold #4ade80]AgentOps:[/] [#e6edf3]{escape(content)}[/]")
                        chat.write("")
                    for tc in tcs:
                        fn = tc.get("function", {})
                        chat.write(
                            f"  [bold #22c55e]▶ {escape(str(fn.get('name', '?')))}[/]"
                            f"[#8b949e]({escape(str(fn.get('arguments', '{}'))[:100])})[/]"
                        )
                    chat.write("")
                elif content:
                    chat.write(
                        Panel(
                            Text(content, style="#e6edf3"),
                            title="[bold #4ade80]AGENTOPS COURSE AGENT[/]",
                            border_style="#2ea043",
                            padding=(1, 2),
                        )
                    )
                    chat.write("")
            elif role == "tool":
                first_line = (content.splitlines()[0] if content else "").strip()[:100]
                name = str(msg.get("name", "tool"))
                chat.write(f"    [#8b949e]↳ {escape(name)}: {escape(first_line)}[/]")
                chat.write("")

        if self.agent.session_status in {"interrupted", "error", "active"}:
            chat.write(
                "[bold #facc15]● This session was interrupted mid-turn. "
                "Type /continue to resume from where it left off.[/]"
            )
            chat.write("")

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
                chat.write("")
                done.set()

            self.push_screen(ApprovalModal(request), _on_dismiss)

        self.call_from_thread(_open_modal)
        done.wait()
        return result_box["approved"]

    def action_stop_run(self) -> None:
        if self._busy:
            self.agent.request_stop()
            self._write_notice("Stop requested — saving recovery checkpoint and pausing...", "#facc15")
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
        chat.write("")

    # ------------------------------------------------------------------
    # Slash command autocomplete menu
    # ------------------------------------------------------------------

    def _update_slash_menu(self, value: str) -> None:
        menu = self.query_one("#slash-menu", Static)
        if not value.startswith("/") or " " in value:
            self._ac_matches = []
            self._ac_index = 0
            menu.remove_class("visible")
            return

        prefix = value.lower()
        matches = [item for item in SLASH_COMMANDS if item[0].startswith(prefix)]
        if not matches or (len(matches) == 1 and matches[0][0] == prefix):
            self._ac_matches = []
            self._ac_index = 0
            menu.remove_class("visible")
            return

        self._ac_matches = matches
        if self._ac_index >= len(matches):
            self._ac_index = 0

        lines: list[str] = []
        for idx, (_cmd, usage, desc, _takes_arg) in enumerate(matches[:7]):
            if idx == self._ac_index:
                lines.append(f"[bold #0d1117 on #4ade80] ▸ {escape(usage):<22} {escape(desc)} [/]")
            else:
                lines.append(f"   [bold #4ade80]{escape(usage):<22}[/] [#8b949e]{escape(desc)}[/]")
        if len(matches) > 7:
            lines.append(f"   [#8b949e]… +{len(matches) - 7} more (Tab to complete, ↑/↓ to select)[/]")
        else:
            lines.append("   [#8b949e]Tab: autocomplete  •  ↑/↓: select  •  Esc: close[/]")

        menu.update("\n".join(lines))
        menu.add_class("visible")

    def _hide_slash_menu(self) -> None:
        self._ac_matches = []
        self._ac_index = 0
        self.query_one("#slash-menu", Static).remove_class("visible")

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "prompt-input":
            self._update_slash_menu(event.value)

    def on_key(self, event: events.Key) -> None:
        if not self._ac_matches:
            return
        prompt_input = self.query_one("#prompt-input", Input)
        if self.focused is not prompt_input:
            return

        if event.key == "down":
            self._ac_index = (self._ac_index + 1) % len(self._ac_matches)
            self._update_slash_menu(prompt_input.value)
            event.prevent_default()
            event.stop()
        elif event.key == "up":
            self._ac_index = (self._ac_index - 1) % len(self._ac_matches)
            self._update_slash_menu(prompt_input.value)
            event.prevent_default()
            event.stop()
        elif event.key == "tab":
            cmd, _usage, _desc, takes_arg = self._ac_matches[self._ac_index]
            completed = f"{cmd} " if takes_arg else cmd
            prompt_input.value = completed
            prompt_input.cursor_position = len(completed)
            self._hide_slash_menu()
            event.prevent_default()
            event.stop()
        elif event.key == "escape":
            self._hide_slash_menu()
            event.prevent_default()
            event.stop()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        self._hide_slash_menu()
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
                padding=(1, 2),
            )
        )
        chat.write("")
        self._step_items.clear()
        self._busy = True
        self._refresh_stats()
        self._render_step_sidebar()
        self._run_agent_turn(prompt)

    @work(thread=True)
    def _run_agent_turn(self, prompt: str) -> None:
        try:
            self.agent.run_turn(prompt, on_event=self._on_agent_event_thread)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self._handle_event, AgentError(str(exc)))
        finally:
            self.call_from_thread(self._finish_turn)

    @work(thread=True)
    def _run_resume_turn(self) -> None:
        try:
            self.agent.resume_turn(on_event=self._on_agent_event_thread)
        except Exception as exc:  # noqa: BLE001
            self.call_from_thread(self._handle_event, AgentError(str(exc)))
        finally:
            self.call_from_thread(self._finish_turn)

    def _on_agent_event_thread(self, event: AgentEvent) -> None:
        self.call_from_thread(self._handle_event, event)

    def _finish_turn(self) -> None:
        now = time.monotonic()
        for item in self._step_items:
            if item.status == "running":
                item.status = "done"
                item.ended_at = now
        self._busy = False
        self._refresh_stats()
        self._render_step_sidebar()

    def _handle_event(self, event: AgentEvent) -> None:
        chat = self.query_one("#chat-log", RichLog)
        now = time.monotonic()

        if isinstance(event, StepStarted):
            # Mark previous step done
            for item in self._step_items:
                if item.status == "running":
                    item.status = "done"
                    item.ended_at = now
            self._step_items.append(
                _StepTrackerItem(
                    step=event.step,
                    status="running",
                    detail="Thinking...",
                    started_at=now,
                )
            )
            self._render_step_sidebar()

            step_label = (
                f"Step {event.step}/{event.max_steps}"
                if event.max_steps > 0
                else f"Step {event.step}"
            )
            chat.write(
                f"[#30363d]──[/] [bold #4ade80]{step_label}[/] "
                f"[#8b949e]• ctx ~{event.context_tokens:,} tok[/] [#30363d]──[/]"
            )
            chat.write("")

        elif isinstance(event, ToolCallStarted):
            if self._step_items:
                self._step_items[-1].detail = event.tool_name
                self._render_step_sidebar()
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
            chat.write("")

        elif isinstance(event, AssistantMessage):
            if event.is_final:
                if self._step_items:
                    self._step_items[-1].status = "done"
                    self._step_items[-1].detail = "Done"
                    self._step_items[-1].ended_at = now
                    self._render_step_sidebar()
                chat.write(
                    Panel(
                        Text(event.content, style="#e6edf3"),
                        title=f"[bold #4ade80]AGENTOPS COURSE AGENT[/] [#8b949e](step {event.step})[/]",
                        border_style="#2ea043",
                        padding=(1, 2),
                    )
                )
                chat.write("")
            else:
                chat.write(
                    f"[bold #4ade80]AgentOps:[/] [#e6edf3]{escape(event.content.strip())}[/]"
                )
                chat.write("")

        elif isinstance(event, SystemNotice):
            color = "#facc15" if event.level == "warning" else "#4ade80"
            chat.write(f"  [{color}]ℹ {escape(event.message)}[/]")
            chat.write("")

        elif isinstance(event, AgentError):
            if self._step_items:
                self._step_items[-1].status = "error"
                self._step_items[-1].detail = "Error"
                self._step_items[-1].ended_at = now
                self._render_step_sidebar()
            chat.write(
                Panel(
                    Text(event.message, style="#fecaca"),
                    title="[bold #f87171]ERROR[/]",
                    border_style="#ef4444",
                    padding=(1, 2),
                )
            )
            chat.write("")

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
            chat.write(Panel(escape(HELP_TEXT), title="[bold #4ade80]COMMANDS[/]", border_style="#2ea043", padding=(1, 2)))
            chat.write("")
            return

        if cmd == "/continue":
            if len(self.agent.messages) <= 1:
                self._write_notice("No active conversation to continue.", "#facc15")
                return
            self._step_items.clear()
            self._busy = True
            self._refresh_stats()
            self._render_step_sidebar()
            self._run_resume_turn()
            return

        if cmd == "/resume":
            try:
                if arg:
                    data = self.agent.load_session(arg)
                else:
                    data = self.agent.resume_latest_session()
                    if data is None:
                        self._write_notice("No previous sessions found for this workspace.", "#facc15")
                        return
                chat.clear()
                self._step_items.clear()
                self._replay_session_history()
                self._render_step_sidebar()
            except KeyError as exc:
                self._write_notice(str(exc), "#f87171")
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
            chat.write(Panel(escape("\n".join(lines)), title="[bold #4ade80]CHECKPOINTS[/]", border_style="#2ea043", padding=(1, 2)))
            chat.write("")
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
                f"{s['session_id']}  |  {s.get('status', 'completed'):<11}  |  steps:{s.get('step_count', 0):<3}  |  {s['model']}  |  {s['title'] or '(untitled)'}  |  {s['updated_at']}"
                for s in sessions
            ]
            chat.write(Panel(escape("\n".join(lines)), title="[bold #4ade80]SESSIONS[/]", border_style="#2ea043", padding=(1, 2)))
            chat.write("")
            return

        if cmd == "/load":
            if not arg:
                self._write_notice("Usage: /load <session_id>", "#facc15")
                return
            try:
                self.agent.load_session(arg)
                chat.clear()
                self._step_items.clear()
                self._replay_session_history()
                self._render_step_sidebar()
            except KeyError as exc:
                self._write_notice(str(exc), "#f87171")
            return

        if cmd == "/memory":
            items = self.agent.memory_store.search_memories(query=arg, limit=20)
            if not items:
                self._write_notice("No persistent memories found.")
                return
            lines = [f"- [{m['key']}] ({m['tags'] or 'general'}): {m['content']}" for m in items]
            chat.write(Panel(escape("\n".join(lines)), title="[bold #4ade80]PERSISTENT MEMORY[/]", border_style="#2ea043", padding=(1, 2)))
            chat.write("")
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
            self._step_items.clear()
            self.query_one("#chat-log", RichLog).clear()
            self._render_step_sidebar()
            self._write_notice(f"Started new session '{new_id}'.")
            return

        self._write_notice(f"Unknown command: '{cmd}'. Type /help for available commands.", "#facc15")
