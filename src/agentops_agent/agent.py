"""Core ReAct / tool-calling coding agent powered by LiteLLM."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from typing import Any, Callable

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
import litellm

from .config import AgentConfig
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
from .guardrails import ApprovalRequest, CommandGuardrails
from .memory import ContextManager, MemoryStore
from .sandbox import WorkspaceSandbox
from .tools import ToolRegistry
from .usage import UsageTracker

# Keep LiteLLM quiet so it doesn't corrupt the Textual terminal UI,
# and drop provider-unsupported params (e.g. temperature on reasoning/newer Gemini models).
litellm.suppress_debug_info = True
litellm.drop_params = True

MUTATING_TOOLS = frozenset({"write_file", "edit_file", "run_command"})
TRANSIENT_ERROR_MARKERS = (
    "timeout",
    "timed out",
    "connection",
    "rate limit",
    "429",
    "502",
    "503",
    "504",
    "temporarily unavailable",
    "service unavailable",
    "overloaded",
    "reset by peer",
)


SYSTEM_PROMPT_TEMPLATE = """You are the AgentOps Course Agent, a collaborative, conversational software engineering coding agent.
You operate strictly inside the sandboxed workspace: {workspace}

Conversation & Collaboration Style:
- Be genuinely conversational and transparent with the user — do NOT silently fire off chains of tool calls without talking to them.
- Before running tools, briefly share what you're about to check or do in 1-2 friendly, plain-English sentences so the user can follow your thinking in real time.
- Narrate key findings and milestones as you go (e.g., what you discovered in the files, your plan before editing, and what the verification results showed).
- If requirements are ambiguous or there's an important design choice, ask the user before making big assumptions.

Engineering Guidelines:
1. Always inspect existing files with `list_files`, `read_file`, or `search_code` before making assumptions.
2. Prefer targeted `edit_file` changes over rewriting whole files when modifying existing code; use `write_file` for new files.
3. After writing or editing code, ALWAYS verify your work using `verify_code` or `run_command` (e.g. run tests, syntax checks, or execute scripts).
4. Respect workspace sandboxing and command guardrails; never attempt to access files outside the workspace.
5. Use `remember` to store important project conventions or facts for future sessions, and `recall_memory` when helpful.
6. Keep responses clear, concise, and helpful.
{memory_block}
"""


class CodingAgent:
    """Sandboxed, observable coding agent with memory, checkpointing, and usage stats."""

    def __init__(
        self,
        config: AgentConfig,
        *,
        completion_fn: Callable[..., Any] | None = None,
        approval_callback: Callable[[ApprovalRequest], bool] | None = None,
    ) -> None:
        self.config = config
        self.workspace_root = config.resolved_workspace()
        self.sandbox = WorkspaceSandbox(self.workspace_root)
        self.guardrails = CommandGuardrails(
            self.workspace_root,
            allow_network=config.allow_network_commands,
        )
        self.memory_store = MemoryStore(config.resolved_state_dir())
        self.context_manager = ContextManager(max_context_tokens=config.max_context_tokens)
        self.tools = ToolRegistry(
            self.sandbox,
            self.guardrails,
            memory_store=self.memory_store,
            approval_callback=approval_callback,
            command_timeout=config.command_timeout,
            max_file_read_bytes=config.max_file_read_bytes,
            max_command_output_chars=config.max_command_output_chars,
        )
        self.usage = UsageTracker()
        self._completion_fn = completion_fn or litellm.completion

        self.session_id: str = f"sess-{uuid.uuid4().hex[:8]}"
        self.session_status: str = "completed"
        self.step_count: int = 0
        self.messages: list[dict[str, Any]] = [self._build_system_message()]
        self._stop_event = threading.Event()

    def set_approval_callback(
        self, callback: Callable[[ApprovalRequest], bool] | None
    ) -> None:
        self.tools.approval_callback = callback

    def request_stop(self) -> None:
        """Signal the currently running turn to stop gracefully."""
        self._stop_event.set()

    def clear_stop(self) -> None:
        self._stop_event.clear()

    def _build_system_message(self) -> dict[str, str]:
        mem_text = self.memory_store.format_memories_for_prompt()
        memory_block = f"\n{mem_text}\n" if mem_text else ""
        return {
            "role": "system",
            "content": SYSTEM_PROMPT_TEMPLATE.format(
                workspace=self.workspace_root,
                memory_block=memory_block,
            ),
        }

    def _emit(
        self,
        on_event: Callable[[AgentEvent], None] | None,
        event: AgentEvent,
    ) -> None:
        if on_event is not None:
            on_event(event)

    def _emit_usage(self, on_event: Callable[[AgentEvent], None] | None) -> None:
        self._emit(
            on_event,
            UsageUpdated(
                prompt_tokens=self.usage.prompt_tokens,
                completion_tokens=self.usage.completion_tokens,
                total_tokens=self.usage.total_tokens,
                total_cost_usd=self.usage.total_cost_usd,
                llm_calls=self.usage.llm_calls,
                tool_calls=self.usage.tool_calls,
                elapsed_s=self.usage.elapsed_s,
            ),
        )

    @staticmethod
    def _is_transient_error(exc: Exception) -> bool:
        msg = f"{type(exc).__name__}: {exc}".lower()
        return any(marker in msg for marker in TRANSIENT_ERROR_MARKERS)

    def _call_llm_with_retry(
        self,
        tool_schemas: list[dict[str, Any]],
        on_event: Callable[[AgentEvent], None] | None,
    ) -> Any:
        attempts = max(1, self.config.llm_max_retries + 1)
        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                return self._completion_fn(
                    model=self.config.model,
                    messages=self.messages,
                    tools=tool_schemas,
                    tool_choice="auto",
                    temperature=self.config.temperature,
                )
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt < attempts and self._is_transient_error(exc) and not self._stop_event.is_set():
                    wait_s = self.config.llm_retry_backoff_s * attempt
                    self._emit(
                        on_event,
                        SystemNotice(
                            f"Transient LLM/network error (attempt {attempt}/{attempts}): {exc}. Retrying in {wait_s:.1f}s...",
                            level="warning",
                        ),
                    )
                    self._stop_event.wait(timeout=wait_s)
                    if self._stop_event.is_set():
                        raise
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def run_turn(
        self,
        user_prompt: str,
        *,
        on_event: Callable[[AgentEvent], None] | None = None,
    ) -> str:
        """Execute a full user turn dynamically until completion, stop request, or optional cap."""
        self.clear_stop()
        if self.config.auto_checkpoint:
            cp_id = self.save_checkpoint(label=f"auto-turn-start-{self.step_count + 1}")
            self._emit(on_event, SystemNotice(f"Turn checkpoint saved: {cp_id}"))

        self.messages.append({"role": "user", "content": user_prompt})
        self.save_session(status="active")
        return self._execute_loop(on_event=on_event)

    def resume_turn(
        self,
        *,
        on_event: Callable[[AgentEvent], None] | None = None,
    ) -> str:
        """Continue an interrupted or errored turn from the saved message history."""
        self.clear_stop()
        if len(self.messages) <= 1:
            msg = "Nothing to resume in this session yet."
            self._emit(on_event, SystemNotice(msg, level="warning"))
            return msg
        self._emit(on_event, SystemNotice(f"Resuming session {self.session_id} from step {self.step_count}..."))
        self.save_session(status="active")
        return self._execute_loop(on_event=on_event)

    def _execute_loop(
        self,
        *,
        on_event: Callable[[AgentEvent], None] | None = None,
    ) -> str:
        tool_schemas = self.tools.get_openai_schemas()
        turn_step = 0
        recent_signatures: list[str] = []

        while True:
            if self._stop_event.is_set():
                cp_note = ""
                if self.config.auto_checkpoint:
                    cp_id = self.save_checkpoint(label=f"auto-cancelled-step-{self.step_count}")
                    cp_note = f" Recovery checkpoint: {cp_id}."
                stop_msg = (
                    f"Stopped by user request.{cp_note} "
                    "Use /continue to resume right where you left off."
                )
                self._emit(on_event, SystemNotice(stop_msg, level="warning"))
                self.save_session(status="interrupted")
                return stop_msg

            turn_step += 1
            if self.config.max_steps > 0 and turn_step > self.config.max_steps:
                limit_msg = (
                    f"Reached configured step limit ({self.config.max_steps}). "
                    "Use /continue to keep going or /max-steps auto for unlimited dynamic steps."
                )
                self._emit(on_event, SystemNotice(limit_msg, level="warning"))
                self.save_session(status="interrupted")
                return limit_msg

            self.step_count += 1

            # Context window management
            if self.context_manager.needs_compaction(self.messages):
                self.messages, note = self.context_manager.compact(self.messages)
                self._emit(on_event, SystemNotice(note, level="warning"))

            ctx_tokens = self.context_manager.estimate(self.messages)
            self._emit(
                on_event,
                StepStarted(
                    step=turn_step,
                    max_steps=self.config.max_steps,
                    context_tokens=ctx_tokens,
                ),
            )

            # Call LLM with transient retry
            t0 = time.perf_counter()
            try:
                response = self._call_llm_with_retry(tool_schemas, on_event)
            except Exception as exc:  # noqa: BLE001
                cp_note = ""
                if self.config.auto_checkpoint:
                    cp_id = self.save_checkpoint(label=f"auto-error-step-{self.step_count}")
                    cp_note = f" Recovery checkpoint saved: {cp_id}."
                err_msg = (
                    f"LLM call failed ({self.config.model}): {exc}.{cp_note} "
                    "Session saved — use /continue to retry from this exact step."
                )
                self._emit(on_event, AgentError(err_msg))
                self.save_session(status="error")
                return err_msg
            llm_duration = time.perf_counter() - t0

            # Extract usage & cost
            prompt_toks, completion_toks, total_toks, cost_usd = self._extract_usage(response)
            self.usage.record_llm_call(
                step=self.step_count,
                model=self.config.model,
                prompt_tokens=prompt_toks,
                completion_tokens=completion_toks,
                total_tokens=total_toks,
                cost_usd=cost_usd,
                duration_s=llm_duration,
            )
            self._emit_usage(on_event)

            choice = response.choices[0]
            msg = choice.message
            content = getattr(msg, "content", None) or ""
            raw_tool_calls = getattr(msg, "tool_calls", None) or []

            if raw_tool_calls:
                serialized_tcs = [self._serialize_tool_call(tc) for tc in raw_tool_calls]
                assistant_record: dict[str, Any] = {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": serialized_tcs,
                }
                self.messages.append(assistant_record)

                if content.strip():
                    self._emit(
                        on_event,
                        AssistantMessage(step=turn_step, content=content, is_final=False),
                    )

                step_sig_parts: list[str] = []
                mutated = False
                for tc in serialized_tcs:
                    tc_id = tc["id"]
                    fn_name = tc["function"]["name"]

                    if self._stop_event.is_set():
                        # Keep message history valid for future resume
                        self.messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc_id,
                                "name": fn_name,
                                "content": "[CANCELLED] Tool execution skipped due to user stop request.",
                            }
                        )
                        continue

                    raw_args = tc["function"].get("arguments", "{}")
                    try:
                        parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                        if not isinstance(parsed_args, dict):
                            parsed_args = {}
                    except json.JSONDecodeError:
                        parsed_args = {}

                    step_sig_parts.append(f"{fn_name}:{json.dumps(parsed_args, sort_keys=True)}")

                    self._emit(
                        on_event,
                        ToolCallStarted(step=turn_step, tool_name=fn_name, arguments=parsed_args),
                    )
                    result = self.tools.execute(fn_name, parsed_args)
                    self.usage.record_tool_call(result.duration_ms)
                    if result.ok and fn_name in MUTATING_TOOLS:
                        mutated = True

                    self._emit(
                        on_event,
                        ToolCallFinished(
                            step=turn_step,
                            tool_name=fn_name,
                            ok=result.ok,
                            output=result.output,
                            duration_ms=result.duration_ms,
                        ),
                    )
                    self._emit_usage(on_event)

                    self.messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc_id,
                            "name": fn_name,
                            "content": result.to_message_content(),
                        }
                    )

                # Event-driven recovery checkpoint whenever workspace state mutated
                if self.config.auto_checkpoint and mutated:
                    cp_id = self.save_checkpoint(label=f"auto-mutation-step-{self.step_count}")
                    self._emit(on_event, SystemNotice(f"State checkpoint saved: {cp_id}"))

                # Doom-loop guard: prevent infinite repetition of identical tool calls
                if step_sig_parts:
                    step_sig = "|".join(step_sig_parts)
                    recent_signatures.append(step_sig)
                    limit = max(2, self.config.repeat_tool_limit)
                    if len(recent_signatures) >= limit and len(set(recent_signatures[-limit:])) == 1:
                        loop_msg = (
                            f"Detected {limit} identical consecutive tool calls ({step_sig[:80]}). "
                            "Pausing so you can review or guide the next step."
                        )
                        self._emit(on_event, SystemNotice(loop_msg, level="warning"))
                        self.save_session(status="interrupted")
                        return loop_msg

                self.save_session(status="active")
                continue

            # Final assistant answer (no more tool calls)
            self.messages.append({"role": "assistant", "content": content})
            self._emit(on_event, AssistantMessage(step=turn_step, content=content, is_final=True))
            self.save_session(status="completed")
            return content

    # ------------------------------------------------------------------
    # Session, checkpoint, and context management helpers
    # ------------------------------------------------------------------

    def save_session(self, status: str | None = None) -> None:
        if status is not None:
            self.session_status = status
        self.memory_store.save_session(
            session_id=self.session_id,
            workspace=str(self.workspace_root),
            model=self.config.model,
            messages=self.messages,
            usage=self.usage.to_dict(),
            status=self.session_status,
            step_count=self.step_count,
        )

    def load_session(self, session_id: str) -> dict[str, Any]:
        data = self.memory_store.load_session(session_id)
        if data is None:
            raise KeyError(f"Session '{session_id}' not found.")
        self.session_id = data["session_id"]
        self.messages = data["messages"]
        self.usage.load_dict(data["usage"])
        self.session_status = str(data.get("status", "completed"))
        self.step_count = int(data.get("step_count", 0))
        return data

    def resume_latest_session(self) -> dict[str, Any] | None:
        data = self.memory_store.load_latest_session(str(self.workspace_root))
        if data is None:
            return None
        self.session_id = data["session_id"]
        self.messages = data["messages"]
        self.usage.load_dict(data["usage"])
        self.session_status = str(data.get("status", "completed"))
        self.step_count = int(data.get("step_count", 0))
        return data

    def list_sessions(self) -> list[dict[str, Any]]:
        return self.memory_store.list_sessions()

    def reset_session(self) -> str:
        self.session_id = f"sess-{uuid.uuid4().hex[:8]}"
        self.session_status = "completed"
        self.step_count = 0
        self.usage = UsageTracker()
        self.messages = [self._build_system_message()]
        return self.session_id

    def save_checkpoint(self, label: str = "") -> str:
        return self.memory_store.create_checkpoint(
            session_id=self.session_id,
            label=label or f"manual-step-{self.step_count}",
            step=self.step_count,
            messages=self.messages,
            sandbox=self.sandbox,
        )

    def list_checkpoints(self) -> list[dict[str, Any]]:
        return self.memory_store.list_checkpoints(session_id=None)

    def restore_checkpoint(self, checkpoint_id: str) -> dict[str, Any]:
        messages, meta = self.memory_store.restore_checkpoint(checkpoint_id, self.sandbox)
        self.messages = messages
        self.save_session()
        return meta

    def compact_context(self) -> str:
        self.messages, note = self.context_manager.compact(self.messages)
        self.save_session()
        return note

    def set_model(self, model_name: str) -> None:
        self.config.model = model_name.strip()

    # ------------------------------------------------------------------
    # Response parsing helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _serialize_tool_call(tc: Any) -> dict[str, Any]:
        if isinstance(tc, dict):
            return tc
        fn = getattr(tc, "function", None)
        return {
            "id": getattr(tc, "id", f"call_{uuid.uuid4().hex[:8]}"),
            "type": getattr(tc, "type", "function"),
            "function": {
                "name": getattr(fn, "name", ""),
                "arguments": getattr(fn, "arguments", "{}"),
            },
        }

    @staticmethod
    def _extract_usage(response: Any) -> tuple[int, int, int, float]:
        usage = getattr(response, "usage", None)
        if usage is None:
            return 0, 0, 0, 0.0
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
        total_tokens = int(getattr(usage, "total_tokens", prompt_tokens + completion_tokens) or 0)
        cost = 0.0
        try:
            cost = float(litellm.completion_cost(completion_response=response) or 0.0)
        except Exception:  # noqa: BLE001
            cost = 0.0
        return prompt_tokens, completion_tokens, total_tokens, cost
