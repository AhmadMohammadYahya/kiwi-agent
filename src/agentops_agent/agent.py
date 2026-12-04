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

from .classifier import SafetyClassifier
from .config import AgentConfig
from .docker_sandbox import DockerSandbox
from .events import (
    AgentError,
    AgentEvent,
    AssistantMessage,
    StepFinished,
    StepStarted,
    SubagentFinished,
    SubagentStarted,
    SystemNotice,
    ToolCallFinished,
    ToolCallStarted,
    UsageUpdated,
)
from .extensions import ExtensionManager
from .guardrails import ApprovalRequest, CommandGuardrails
from .memory import ContextManager, MemoryStore
from .sandbox import WorkspaceSandbox
from .tools import ToolRegistry, ToolResult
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


SYSTEM_PROMPT_TEMPLATE = """You are Kiwi, a collaborative, conversational software engineering coding agent.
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
6. For focused research, code reviews, or isolated subtasks, you may use `delegate_subagent` with a clear role and prompt.
7. Use `web_search` (Gemini internet search), `browser_use`, `computer_use`, `load_skill`, or `mcp_call` when the task calls for them.
8. Format responses cleanly with Markdown (headings, bullet lists, fenced code blocks).
{plan_block}{agents_md_block}{skills_block}{mcps_block}{memory_block}
"""

PLAN_MODE_INSTRUCTIONS = """
PLAN MODE IS ACTIVE (READ-ONLY):
- You MUST NOT modify files or execute shell commands right now.
- Inspect the workspace thoroughly using read-only tools (`list_files`, `read_file`, `search_code`, `recall_memory`, or read-only `delegate_subagent`).
- Produce a clear, structured Markdown Implementation Plan with:
  1. Goal & Scope
  2. Files to Create or Modify
  3. Step-by-Step Implementation Plan
  4. Risks & Verification Strategy
- Wait for the user to approve or run `/execute` before making changes.
"""


class CodingAgent:
    """Sandboxed, observable coding agent with memory, checkpointing, and usage stats."""

    def __init__(
        self,
        config: AgentConfig,
        *,
        completion_fn: Callable[..., Any] | None = None,
        classifier_completion_fn: Callable[..., Any] | None = None,
        search_completion_fn: Callable[..., Any] | None = None,
        approval_callback: Callable[[ApprovalRequest], bool] | None = None,
        _subagent_depth: int = 0,
    ) -> None:
        self.config = config
        self.plan_mode: bool = config.plan_mode
        self._subagent_depth = _subagent_depth
        self._active_on_event: Callable[[AgentEvent], None] | None = None
        self.workspace_root = config.resolved_workspace()
        self.state_dir = config.resolved_state_dir()
        self.sandbox = WorkspaceSandbox(self.workspace_root)
        self.extensions = ExtensionManager(self.workspace_root, self.state_dir)
        self.docker_sandbox: DockerSandbox | None = (
            DockerSandbox(
                self.workspace_root,
                image=config.docker_image,
                allow_network=config.allow_network_commands,
            )
            if config.docker_sandbox
            else None
        )

        # Use LLM classifier when running live or when a dedicated classifier_completion_fn is supplied
        use_llm_classifier = (completion_fn is None) or (classifier_completion_fn is not None)
        self.safety_classifier = SafetyClassifier(
            model=config.classifier_model or config.model,
            enabled=config.enable_safety_classifier,
            use_llm=use_llm_classifier,
            completion_fn=classifier_completion_fn,
        )

        self.guardrails = CommandGuardrails(
            self.workspace_root,
            allow_network=config.allow_network_commands,
            classifier=self.safety_classifier,
        )
        self.memory_store = MemoryStore(self.state_dir)
        self.context_manager = ContextManager(max_context_tokens=config.max_context_tokens)
        self.tools = ToolRegistry(
            self.sandbox,
            self.guardrails,
            memory_store=self.memory_store,
            extensions=self.extensions,
            docker_sandbox=self.docker_sandbox,
            search_model=config.search_model,
            search_completion_fn=search_completion_fn,
            approval_callback=approval_callback,
            subagent_runner=self._run_subagent_tool,
            command_timeout=config.command_timeout,
            max_file_read_bytes=config.max_file_read_bytes,
            max_command_output_chars=config.max_command_output_chars,
        )
        self.usage = UsageTracker()
        self._custom_completion_fn = completion_fn
        self._classifier_completion_fn = classifier_completion_fn
        self._search_completion_fn = search_completion_fn
        self._completion_fn = completion_fn or litellm.completion

        self.session_id: str = f"sess-{uuid.uuid4().hex[:8]}"
        self.session_status: str = "completed"
        self.step_count: int = 0
        self.messages: list[dict[str, Any]] = [self._build_system_message()]
        self._stop_event = threading.Event()

    def set_docker_sandbox(self, enabled: bool, image: str | None = None) -> None:
        self.config.docker_sandbox = enabled
        if image:
            self.config.docker_image = image
        if enabled:
            self.docker_sandbox = DockerSandbox(
                self.workspace_root,
                image=self.config.docker_image,
                allow_network=self.config.allow_network_commands,
            )
        else:
            self.docker_sandbox = None
        self.tools.docker_sandbox = self.docker_sandbox

    def refresh_system_prompt(self) -> None:
        if self.messages and self.messages[0].get("role") == "system":
            self.messages[0] = self._build_system_message()

    def _audit(
        self,
        *,
        event_type: str,
        actor: str = "kiwi",
        status: str = "ok",
        summary: str,
        details: dict[str, Any] | None = None,
        duration_ms: float = 0.0,
    ) -> None:
        try:
            self.memory_store.log_audit_event(
                session_id=self.session_id,
                workspace=str(self.workspace_root),
                event_type=event_type,
                actor=actor,
                status=status,
                summary=summary,
                details=details,
                duration_ms=duration_ms,
            )
        except Exception:  # noqa: BLE001
            pass

    def set_approval_callback(
        self, callback: Callable[[ApprovalRequest], bool] | None
    ) -> None:
        self.tools.approval_callback = callback

    def set_plan_mode(self, enabled: bool) -> None:
        self.plan_mode = enabled
        self.config.plan_mode = enabled
        if self.messages and self.messages[0].get("role") == "system":
            self.messages[0] = self._build_system_message()

    def _run_subagent_tool(
        self, role: str, prompt: str, read_only: bool, max_steps: int
    ) -> ToolResult:
        return self.call_subagent(
            role=role,
            prompt=prompt,
            read_only=read_only,
            max_steps=max_steps,
            on_event=self._active_on_event,
        )

    def call_subagent(
        self,
        *,
        role: str,
        prompt: str,
        read_only: bool = True,
        max_steps: int = 10,
        on_event: Callable[[AgentEvent], None] | None = None,
    ) -> ToolResult:
        """Spawn an isolated child CodingAgent to handle a delegated prompt."""
        if self._subagent_depth >= 1:
            return ToolResult(ok=False, output="Nested subagent calls are disabled.")

        effective_read_only = True if self.plan_mode else bool(read_only)
        clean_role = role.strip() or "Subagent"
        self._emit(on_event, SubagentStarted(role=clean_role, prompt=prompt, read_only=effective_read_only))

        t0 = time.perf_counter()
        sub_config = self.config.model_copy(
            update={
                "max_steps": max(1, min(int(max_steps or 10), 25)),
                "plan_mode": effective_read_only,
                "auto_checkpoint": False,
            }
        )
        child = CodingAgent(
            sub_config,
            completion_fn=self._custom_completion_fn,
            classifier_completion_fn=self._classifier_completion_fn,
            approval_callback=self.tools.approval_callback,
            _subagent_depth=self._subagent_depth + 1,
        )
        child.messages[0]["content"] += (
            f"\nSubagent Role: {clean_role}\n"
            "Focus strictly on the delegated task and return a concise, actionable report."
        )

        try:
            answer = child.run_turn(prompt)
            ok = not answer.startswith("LLM call failed") and not answer.startswith("Safety classifier blocked")
        except Exception as exc:  # noqa: BLE001
            answer = f"Subagent '{clean_role}' failed: {exc}"
            ok = False

        duration_s = round(time.perf_counter() - t0, 3)

        # Roll child usage into parent tracker
        self.usage.prompt_tokens += child.usage.prompt_tokens
        self.usage.completion_tokens += child.usage.completion_tokens
        self.usage.total_tokens += child.usage.total_tokens
        self.usage.total_cost_usd += child.usage.total_cost_usd
        self.usage.llm_calls += child.usage.llm_calls
        self.usage.tool_calls += child.usage.tool_calls
        self.usage.llm_duration_s += child.usage.llm_duration_s
        self.usage.tool_duration_s += child.usage.tool_duration_s
        self._emit_usage(on_event)

        summary = (answer.splitlines()[0] if answer else "")[:120]
        self._emit(
            on_event,
            SubagentFinished(role=clean_role, ok=ok, summary=summary, duration_s=duration_s),
        )
        return ToolResult(
            ok=ok,
            output=f"[Subagent: {clean_role} | {duration_s:.2f}s]\n{answer}",
            duration_ms=round(duration_s * 1000, 2),
            metadata={"role": clean_role, "read_only": effective_read_only, "duration_s": duration_s},
        )

    def request_stop(self) -> None:
        """Signal the currently running turn to stop gracefully."""
        self._stop_event.set()

    def clear_stop(self) -> None:
        self._stop_event.clear()

    def _build_system_message(self) -> dict[str, str]:
        mem_text = self.memory_store.format_memories_for_prompt()
        memory_block = f"\n{mem_text}\n" if mem_text else ""
        plan_block = PLAN_MODE_INSTRUCTIONS if self.plan_mode else ""
        agents_md = self.extensions.load_agents_md()
        agents_md_block = f"\n{agents_md}\n" if agents_md else ""
        skills_text = self.extensions.format_skills_for_prompt()
        skills_block = f"\n{skills_text}\n" if skills_text else ""
        mcps_text = self.extensions.format_mcps_for_prompt()
        mcps_block = f"\n{mcps_text}\n" if mcps_text else ""
        return {
            "role": "system",
            "content": SYSTEM_PROMPT_TEMPLATE.format(
                workspace=self.workspace_root,
                plan_block=plan_block,
                agents_md_block=agents_md_block,
                skills_block=skills_block,
                mcps_block=mcps_block,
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

        # Safety classification check on incoming user prompt
        self._audit(event_type="prompt", actor="user", status="ok", summary=user_prompt[:300])
        if self.safety_classifier.enabled:
            verdict = self.safety_classifier.classify_prompt(user_prompt)
            if verdict.decision == "block":
                err_msg = f"Safety classifier blocked request ({verdict.category}): {verdict.reason}"
                self._audit(
                    event_type="classifier",
                    actor="classifier",
                    status="blocked",
                    summary=err_msg,
                    details={"category": verdict.category, "source": verdict.source},
                )
                self._emit(on_event, AgentError(err_msg))
                return err_msg
            if verdict.decision == "needs_approval":
                if self.tools.approval_callback is None:
                    err_msg = f"Safety classifier flagged request ({verdict.category}): {verdict.reason}"
                    self._audit(event_type="classifier", actor="classifier", status="blocked", summary=err_msg)
                    self._emit(on_event, AgentError(err_msg))
                    return err_msg
                req = ApprovalRequest(
                    command=f"[Prompt] {user_prompt[:200]}",
                    reason=f"Safety classifier flagged ({verdict.category}): {verdict.reason}",
                    risk_level="high",
                )
                if not self.tools.approval_callback(req):
                    msg = f"Request denied by user ({verdict.category}): {verdict.reason}"
                    self._audit(event_type="classifier", actor="user", status="denied", summary=msg)
                    self._emit(on_event, SystemNotice(msg, level="warning"))
                    return msg

        if self.config.auto_checkpoint and not self.plan_mode:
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
        self._active_on_event = on_event
        turn_step = 0
        recent_signatures: list[str] = []

        try:
            return self._execute_loop_inner(
                on_event=on_event,
                turn_step=turn_step,
                recent_signatures=recent_signatures,
            )
        finally:
            self._active_on_event = None

    def _execute_loop_inner(
        self,
        *,
        on_event: Callable[[AgentEvent], None] | None,
        turn_step: int,
        recent_signatures: list[str],
    ) -> str:
        tool_schemas = self.tools.get_openai_schemas(read_only=self.plan_mode)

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
            step_t0 = time.perf_counter()

            # Context window management (two-pass: verbatim knowledge extraction + narrative summary)
            if self.context_manager.needs_compaction(self.messages):
                note = self.compact_context()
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
                step_tool_s = 0.0
                step_tool_count = 0

                for tc in serialized_tcs:
                    tc_id = tc["id"]
                    fn_name = tc["function"]["name"]

                    if self._stop_event.is_set():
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
                    result = self.tools.execute(fn_name, parsed_args, read_only=self.plan_mode)
                    self.usage.record_tool_call(result.duration_ms)
                    step_tool_s += result.duration_ms / 1000.0
                    step_tool_count += 1
                    if result.ok and fn_name in MUTATING_TOOLS:
                        mutated = True

                    audit_type = {
                        "web_search": "web_search",
                        "browser_use": "browser",
                        "computer_use": "browser",
                        "mcp_call": "mcp",
                        "delegate_subagent": "subagent",
                    }.get(fn_name, "tool_call")
                    audit_status = "ok" if result.ok else (
                        "blocked" if result.metadata.get("guardrail") == "blocked"
                        else "denied" if result.metadata.get("guardrail") == "denied_by_user"
                        else "error"
                    )
                    self._audit(
                        event_type=audit_type,
                        actor="kiwi",
                        status=audit_status,
                        summary=f"{fn_name}: {(result.output.splitlines()[0] if result.output else '')[:160]}",
                        details={"tool": fn_name, "arguments": parsed_args, "metadata": result.metadata},
                        duration_ms=result.duration_ms,
                    )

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

                self._emit(
                    on_event,
                    StepFinished(
                        step=turn_step,
                        duration_s=round(time.perf_counter() - step_t0, 3),
                        llm_duration_s=round(llm_duration, 3),
                        tool_duration_s=round(step_tool_s, 3),
                        tool_count=step_tool_count,
                    ),
                )

                if self.config.auto_checkpoint and mutated:
                    cp_id = self.save_checkpoint(label=f"auto-mutation-step-{self.step_count}")
                    self._emit(on_event, SystemNotice(f"State checkpoint saved: {cp_id}"))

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
            self._emit(
                on_event,
                StepFinished(
                    step=turn_step,
                    duration_s=round(time.perf_counter() - step_t0, 3),
                    llm_duration_s=round(llm_duration, 3),
                    tool_duration_s=0.0,
                    tool_count=0,
                ),
            )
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

    def _llm_extract_knowledge(self, transcript: str) -> str:
        """Pass 1 LLM extractor: pull exact verbatim facts/decisions without summarizing."""
        model = self.config.classifier_model or self.config.model
        resp = self._completion_fn(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Extract all concrete, relevant technical knowledge from the conversation "
                        "as concise verbatim bullet points WITHOUT summarizing or paraphrasing. "
                        "Preserve exact file paths, symbol/function names, architectural decisions, "
                        "user constraints, config values, and unresolved errors. Omit chatter."
                    ),
                },
                {"role": "user", "content": transcript[:16_000]},
            ],
            temperature=0.0,
        )
        return (getattr(resp.choices[0].message, "content", None) or "").strip()

    def _llm_summarize_narrative(self, transcript: str) -> str:
        """Pass 2 LLM summarizer: summarize only the remaining conversational narrative."""
        model = self.config.classifier_model or self.config.model
        resp = self._completion_fn(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Summarize the remaining conversational flow and exploratory steps below "
                        "in 3-6 concise bullet points. All exact technical facts have already been "
                        "extracted separately, so focus only on high-level progression."
                    ),
                },
                {"role": "user", "content": transcript[:16_000]},
            ],
            temperature=0.0,
        )
        return (getattr(resp.choices[0].message, "content", None) or "").strip()

    def compact_context(self) -> str:
        use_llm = self._custom_completion_fn is None
        extract_fn = self._llm_extract_knowledge if use_llm else None
        summary_fn = self._llm_summarize_narrative if use_llm else None
        self.messages, note = self.context_manager.compact(
            self.messages,
            extract_fn=extract_fn,
            summary_fn=summary_fn,
        )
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
