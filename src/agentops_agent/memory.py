"""In-session context management, cross-session SQLite memory, and checkpointing."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .sandbox import WorkspaceSandbox


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def estimate_tokens(messages: list[dict[str, Any]]) -> int:
    """Estimate token count for a list of chat messages."""
    total_chars = 0
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str):
            total_chars += len(content)
        elif isinstance(content, list):
            total_chars += len(json.dumps(content))
        if msg.get("tool_calls"):
            total_chars += len(json.dumps(msg["tool_calls"]))
        total_chars += 16  # message framing overhead
    return max(1, total_chars // 4)


EXTRACTED_KNOWLEDGE_HEADER = "[Extracted Verbatim Knowledge — Do Not Summarize]"
NARRATIVE_SUMMARY_HEADER = "[Compacted Narrative Summary of Earlier Turns]"


class ContextManager:
    """Middle-out two-pass context manager:
    1. Preserve the system prompt verbatim.
    2. Preserve the oldest `keep_initial` (default 10) conversation messages intact.
    3. Preserve the newest `keep_recent` (default 10) conversation messages intact.
    4. Scan the full context to extract all relevant knowledge WITHOUT summarization.
    5. Summarize only the compacted middle turns between head and tail.
    """

    def __init__(
        self,
        max_context_tokens: int = 32_000,
        keep_recent: int = 10,
        keep_initial: int = 10,
    ) -> None:
        self.max_context_tokens = max_context_tokens
        self.keep_recent = keep_recent
        self.keep_initial = keep_initial

    def estimate(self, messages: list[dict[str, Any]]) -> int:
        return estimate_tokens(messages)

    def needs_compaction(self, messages: list[dict[str, Any]]) -> bool:
        return self.estimate(messages) > int(self.max_context_tokens * 0.8)

    def extract_verbatim_knowledge(
        self,
        messages: list[dict[str, Any]],
        extract_fn: Callable[[str], str] | None = None,
    ) -> str:
        """Pass 1: Scan full context and extract exact, lossless knowledge without summarization."""
        prior_blocks: list[str] = []
        user_requirements: list[str] = []
        files_modified: list[str] = []
        files_inspected: list[str] = []
        commands_and_checks: list[str] = []
        errors_and_blockers: list[str] = []
        saved_memories: list[str] = []
        raw_context_lines: list[str] = []

        for msg in messages:
            role = msg.get("role", "")
            content = str(msg.get("content") or "").strip()

            # Carry forward previously extracted verbatim knowledge untouched
            if role == "system" and content.startswith(EXTRACTED_KNOWLEDGE_HEADER):
                prior_body = content[len(EXTRACTED_KNOWLEDGE_HEADER) :].strip()
                if prior_body:
                    prior_blocks.append(prior_body)
                continue

            if role == "system":
                continue

            if role == "user" and content:
                user_requirements.append(content)
                raw_context_lines.append(f"USER: {content}")
                continue

            if role == "assistant":
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function", {})
                    name = str(fn.get("name", ""))
                    raw_args = fn.get("arguments", "{}")
                    try:
                        args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    except (json.JSONDecodeError, TypeError):
                        args = {}

                    if name in {"write_file", "edit_file"} and args.get("path"):
                        files_modified.append(f"{name}: {args['path']}")
                    elif name in {"read_file", "search_code"} and args.get("path"):
                        files_inspected.append(f"{name}: {args['path']}")
                    elif name == "run_command" and args.get("command"):
                        commands_and_checks.append(f"cmd: {args['command']}")
                    elif name == "verify_code":
                        target = args.get("command") or args.get("path") or "workspace"
                        commands_and_checks.append(f"verify: {target}")
                    elif name == "remember" and args.get("key"):
                        saved_memories.append(f"{args['key']}: {args.get('content', '')}")
                if content:
                    raw_context_lines.append(f"ASSISTANT: {content[:600]}")
                continue

            if role == "tool" and content:
                tname = str(msg.get("name", "tool"))
                first_line = content.splitlines()[0].strip()[:240]
                if content.startswith("[ERROR]") or "Exit code:" in first_line and not first_line.endswith("Exit code: 0"):
                    errors_and_blockers.append(f"{tname}: {first_line}")
                elif "FAIL" in content or "Traceback" in content or "AssertionError" in content:
                    errors_and_blockers.append(f"{tname}: {first_line}")
                raw_context_lines.append(f"TOOL({tname}): {first_line}")

        sections: list[str] = []
        if prior_blocks:
            sections.append("## Prior Extracted Knowledge\n" + "\n\n".join(dict.fromkeys(prior_blocks)))
        if user_requirements:
            uniq_reqs = list(dict.fromkeys(user_requirements))
            sections.append("## Exact User Requirements\n" + "\n".join(f"- {r}" for r in uniq_reqs))
        if files_modified:
            uniq_mod = list(dict.fromkeys(files_modified))
            sections.append("## Files Created / Modified\n" + "\n".join(f"- {f}" for f in uniq_mod))
        if files_inspected:
            uniq_insp = list(dict.fromkeys(files_inspected))
            sections.append("## Files Inspected\n" + "\n".join(f"- {f}" for f in uniq_insp))
        if commands_and_checks:
            uniq_cmds = list(dict.fromkeys(commands_and_checks))
            sections.append("## Commands & Verification\n" + "\n".join(f"- {c}" for c in uniq_cmds))
        if errors_and_blockers:
            uniq_errs = list(dict.fromkeys(errors_and_blockers))
            sections.append("## Observed Errors / Failures\n" + "\n".join(f"- {e}" for e in uniq_errs))
        if saved_memories:
            uniq_mem = list(dict.fromkeys(saved_memories))
            sections.append("## Recorded Decisions & Facts\n" + "\n".join(f"- {m}" for m in uniq_mem))

        # Optional LLM lossless fact extractor (verbatim bullets, no summarization)
        if extract_fn is not None and raw_context_lines:
            try:
                llm_facts = extract_fn("\n".join(raw_context_lines)).strip()
                if llm_facts:
                    sections.append("## Additional Extracted Facts (Verbatim)\n" + llm_facts)
            except Exception:  # noqa: BLE001
                pass

        return "\n\n".join(sections).strip()

    def compact(
        self,
        messages: list[dict[str, Any]],
        summary_fn: Callable[[str], str] | None = None,
        extract_fn: Callable[[str], str] | None = None,
    ) -> tuple[list[dict[str, Any]], str]:
        """Middle-out two-pass compaction:
        1. Keep primary system prompt verbatim.
        2. Keep the oldest `keep_initial` (default 10) messages intact.
        3. Keep the newest `keep_recent` (default 10) messages intact.
        4. Extract all relevant knowledge from the full context without summarization.
        5. Summarize only the middle turns between head and tail.
        """
        # 1. Preserve primary system prompt verbatim
        system_msgs = [m for m in messages[:1] if m.get("role") == "system"]
        raw_body = messages[len(system_msgs) :]

        # Separate any previous compaction system blocks from actual conversation turns
        prior_summaries: list[str] = []
        convo: list[dict[str, Any]] = []
        for m in raw_body:
            content = str(m.get("content") or "").strip()
            if m.get("role") == "system" and content.startswith(EXTRACTED_KNOWLEDGE_HEADER):
                continue  # Carried forward verbatim by extract_verbatim_knowledge(messages)
            if m.get("role") == "system" and content.startswith(NARRATIVE_SUMMARY_HEADER):
                body_txt = content[len(NARRATIVE_SUMMARY_HEADER) :].strip()
                if body_txt:
                    prior_summaries.append(body_txt)
                continue
            convo.append(m)

        if len(convo) <= self.keep_initial + self.keep_recent:
            return messages, "Context is already compact (preserving oldest and recent messages)."

        # 2. Compute safe head boundary (never split an assistant tool_calls from its tool results)
        head_end = min(self.keep_initial, len(convo))
        while head_end < len(convo) and convo[head_end].get("role") == "tool":
            head_end += 1

        # 3. Compute safe tail boundary (never orphan a leading 'tool' message)
        tail_start = max(head_end, len(convo) - self.keep_recent)
        while tail_start < len(convo) and convo[tail_start].get("role") == "tool":
            tail_start += 1

        if tail_start - head_end <= 1:
            return messages, "Not enough middle turns to compact while preserving oldest and recent messages."

        head = convo[:head_end]
        middle = convo[head_end:tail_start]
        recent = convo[tail_start:]

        # 4. Pass 1 — Full-context verbatim knowledge extraction (no summarization)
        extracted_knowledge = self.extract_verbatim_knowledge(messages, extract_fn=extract_fn)

        # 5. Pass 2 — Summarize ONLY the middle narrative turns
        transcript_lines: list[str] = []
        for prev in prior_summaries:
            transcript_lines.append(f"EARLIER SUMMARY: {prev}")
        for m in middle:
            role = m.get("role", "unknown")
            content = str(m.get("content") or "").strip()
            if len(content) > 400:
                content = content[:400] + "..."
            if m.get("tool_calls"):
                names = [tc.get("function", {}).get("name", "?") for tc in m["tool_calls"]]
                transcript_lines.append(f"{role.upper()} called tools: {', '.join(names)}")
            elif content:
                transcript_lines.append(f"{role.upper()}: {content}")

        raw_transcript = "\n".join(transcript_lines)
        if summary_fn is not None and raw_transcript:
            try:
                summary_text = summary_fn(raw_transcript).strip()
            except Exception:  # noqa: BLE001
                summary_text = self._fallback_summary(transcript_lines)
        else:
            summary_text = self._fallback_summary(transcript_lines)

        new_messages: list[dict[str, Any]] = [*system_msgs, *head]
        if extracted_knowledge:
            new_messages.append(
                {
                    "role": "system",
                    "content": f"{EXTRACTED_KNOWLEDGE_HEADER}\n{extracted_knowledge}",
                }
            )
        if summary_text:
            new_messages.append(
                {
                    "role": "system",
                    "content": f"{NARRATIVE_SUMMARY_HEADER}\n{summary_text}",
                }
            )
        new_messages.extend(recent)

        before = self.estimate(messages)
        after = self.estimate(new_messages)
        return (
            new_messages,
            f"Compacted {len(middle)} middle messages (kept first {len(head)} + last {len(recent)}) "
            f"with verbatim knowledge extraction (~{before:,} -> ~{after:,} tokens).",
        )

    @staticmethod
    def _fallback_summary(lines: list[str]) -> str:
        if len(lines) <= 16:
            return "\n".join(lines)
        return "\n".join(lines[:8] + [f"... ({len(lines) - 16} earlier entries omitted) ..."] + lines[-8:])


class MemoryStore:
    """SQLite-backed storage for cross-session memory, sessions, and checkpoints."""

    MAX_SNAPSHOT_FILE_BYTES = 512_000

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.state_dir / "agentops.db"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    key TEXT PRIMARY KEY,
                    content TEXT NOT NULL,
                    tags TEXT DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    workspace TEXT NOT NULL,
                    model TEXT NOT NULL,
                    title TEXT DEFAULT '',
                    status TEXT DEFAULT 'completed',
                    step_count INTEGER DEFAULT 0,
                    messages_json TEXT NOT NULL,
                    usage_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    label TEXT NOT NULL,
                    step INTEGER NOT NULL,
                    messages_json TEXT NOT NULL,
                    files_snapshot_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    workspace TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    status TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    details_json TEXT DEFAULT '{}',
                    duration_ms REAL DEFAULT 0.0
                );
                """
            )
            # Lightweight schema migration for existing DBs
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(sessions)").fetchall()
            }
            if "status" not in cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN status TEXT DEFAULT 'completed'")
            if "step_count" not in cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN step_count INTEGER DEFAULT 0")

    # ------------------------------------------------------------------
    # Persistent cross-session memories
    # ------------------------------------------------------------------

    def save_memory(self, key: str, content: str, tags: str = "") -> None:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memories (key, content, tags, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    content = excluded.content,
                    tags = excluded.tags,
                    updated_at = excluded.updated_at
                """,
                (key.strip(), content.strip(), tags.strip(), now),
            )

    def search_memories(self, query: str = "", limit: int = 10) -> list[dict[str, Any]]:
        q = f"%{query.strip()}%"
        with self._connect() as conn:
            if query.strip():
                rows = conn.execute(
                    """
                    SELECT key, content, tags, updated_at
                    FROM memories
                    WHERE key LIKE ? OR content LIKE ? OR tags LIKE ?
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (q, q, q, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT key, content, tags, updated_at
                    FROM memories
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def delete_memory(self, key: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM memories WHERE key = ?", (key,))
            return cur.rowcount > 0

    def format_memories_for_prompt(self, limit: int = 12) -> str:
        items = self.search_memories("", limit=limit)
        if not items:
            return ""
        lines = [f"- {m['key']}: {m['content']}" for m in items]
        return "Persistent cross-session memories:\n" + "\n".join(lines)

    # ------------------------------------------------------------------
    # Sessions (save / resume across runs)
    # ------------------------------------------------------------------

    def save_session(
        self,
        *,
        session_id: str,
        workspace: str,
        model: str,
        messages: list[dict[str, Any]],
        usage: dict[str, Any],
        title: str = "",
        status: str = "completed",
        step_count: int = 0,
    ) -> None:
        now = _utc_now()
        if not title:
            for msg in messages:
                if msg.get("role") == "user" and msg.get("content"):
                    title = str(msg["content"]).strip().splitlines()[0][:60]
                    break
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (session_id, workspace, model, title, status, step_count, messages_json, usage_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    model = excluded.model,
                    title = CASE WHEN excluded.title != '' THEN excluded.title ELSE sessions.title END,
                    status = excluded.status,
                    step_count = excluded.step_count,
                    messages_json = excluded.messages_json,
                    usage_json = excluded.usage_json,
                    updated_at = excluded.updated_at
                """,
                (
                    session_id,
                    workspace,
                    model,
                    title,
                    status,
                    step_count,
                    json.dumps(messages),
                    json.dumps(usage),
                    now,
                    now,
                ),
            )

    def load_session(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["messages"] = json.loads(data.pop("messages_json"))
        data["usage"] = json.loads(data.pop("usage_json"))
        return data

    def load_latest_session(self, workspace: str | None = None) -> dict[str, Any] | None:
        with self._connect() as conn:
            if workspace:
                row = conn.execute(
                    """
                    SELECT * FROM sessions
                    WHERE workspace = ?
                    ORDER BY updated_at DESC, rowid DESC
                    LIMIT 1
                    """,
                    (workspace,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM sessions ORDER BY updated_at DESC, rowid DESC LIMIT 1"
                ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["messages"] = json.loads(data.pop("messages_json"))
        data["usage"] = json.loads(data.pop("usage_json"))
        return data

    def list_sessions(self, limit: int = 15) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT session_id, workspace, model, title, status, step_count, updated_at
                FROM sessions
                ORDER BY updated_at DESC, rowid DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Checkpointing (conversation + workspace file snapshots)
    # ------------------------------------------------------------------

    def _snapshot_workspace(self, sandbox: WorkspaceSandbox) -> dict[str, str]:
        snapshot: dict[str, str] = {}
        for item in sorted(sandbox.root.rglob("*")):
            if not item.is_file() or sandbox.is_ignored(item):
                continue
            try:
                if item.stat().st_size > self.MAX_SNAPSHOT_FILE_BYTES:
                    continue
                raw = item.read_bytes()
                if b"\x00" in raw[:4096]:
                    continue
                snapshot[sandbox.rel_path(item)] = raw.decode("utf-8", errors="replace")
            except OSError:
                continue
        return snapshot

    def create_checkpoint(
        self,
        *,
        session_id: str,
        label: str,
        step: int,
        messages: list[dict[str, Any]],
        sandbox: WorkspaceSandbox,
        max_auto_checkpoints: int = 30,
    ) -> str:
        checkpoint_id = f"cp-{uuid.uuid4().hex[:8]}"
        snapshot = self._snapshot_workspace(sandbox)
        now = _utc_now()
        resolved_label = label or f"step-{step}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO checkpoints (checkpoint_id, session_id, label, step, messages_json, files_snapshot_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    checkpoint_id,
                    session_id,
                    resolved_label,
                    step,
                    json.dumps(messages),
                    json.dumps(snapshot),
                    now,
                ),
            )
            # Prune oldest auto-checkpoints to keep SQLite lean
            if resolved_label.startswith("auto-"):
                conn.execute(
                    """
                    DELETE FROM checkpoints
                    WHERE label LIKE 'auto-%'
                      AND checkpoint_id NOT IN (
                        SELECT checkpoint_id FROM checkpoints
                        WHERE label LIKE 'auto-%'
                        ORDER BY created_at DESC, rowid DESC
                        LIMIT ?
                      )
                    """,
                    (max_auto_checkpoints,),
                )
        return checkpoint_id

    def list_checkpoints(self, session_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if session_id:
                rows = conn.execute(
                    """
                    SELECT checkpoint_id, session_id, label, step, created_at
                    FROM checkpoints
                    WHERE session_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (session_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT checkpoint_id, session_id, label, step, created_at
                    FROM checkpoints
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def restore_checkpoint(
        self,
        checkpoint_id: str,
        sandbox: WorkspaceSandbox,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Restore conversation history and workspace files to a saved checkpoint."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM checkpoints WHERE checkpoint_id = ?",
                (checkpoint_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Checkpoint '{checkpoint_id}' not found.")

        messages: list[dict[str, Any]] = json.loads(row["messages_json"])
        snapshot: dict[str, str] = json.loads(row["files_snapshot_json"])

        # Remove workspace text files that were created after the checkpoint
        removed = 0
        for item in sorted(sandbox.root.rglob("*")):
            if not item.is_file() or sandbox.is_ignored(item):
                continue
            rel = sandbox.rel_path(item)
            if rel not in snapshot:
                try:
                    raw = item.read_bytes()
                    if b"\x00" not in raw[:4096] and len(raw) <= self.MAX_SNAPSHOT_FILE_BYTES:
                        item.unlink()
                        removed += 1
                except OSError:
                    pass

        # Restore snapshotted files
        restored = 0
        for rel, content in snapshot.items():
            target = sandbox.resolve_path(rel, must_exist=False)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            restored += 1

        meta = {
            "checkpoint_id": checkpoint_id,
            "label": row["label"],
            "step": row["step"],
            "files_restored": restored,
            "files_removed": removed,
        }
        return messages, meta

    # ------------------------------------------------------------------
    # Cross-session Audit Log
    # ------------------------------------------------------------------

    def log_audit_event(
        self,
        *,
        session_id: str,
        workspace: str,
        event_type: str,
        actor: str,
        status: str,
        summary: str,
        details: dict[str, Any] | None = None,
        duration_ms: float = 0.0,
    ) -> int:
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO audit_log (timestamp, session_id, workspace, event_type, actor, status, summary, details_json, duration_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    session_id,
                    workspace,
                    event_type,
                    actor,
                    status,
                    summary[:500],
                    json.dumps(details or {}, default=str)[:8000],
                    round(float(duration_ms), 2),
                ),
            )
            return int(cur.lastrowid or 0)

    def query_audit_logs(
        self,
        *,
        session_id: str = "",
        event_type: str = "",
        status: str = "",
        query: str = "",
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if session_id.strip():
            clauses.append("session_id = ?")
            params.append(session_id.strip())
        if event_type.strip():
            clauses.append("event_type = ?")
            params.append(event_type.strip())
        if status.strip():
            clauses.append("status = ?")
            params.append(status.strip())
        if query.strip():
            clauses.append("(summary LIKE ? OR details_json LIKE ? OR actor LIKE ?)")
            like = f"%{query.strip()}%"
            params.extend([like, like, like])

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM audit_log {where} ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["details"] = json.loads(d.pop("details_json") or "{}")
            except json.JSONDecodeError:
                d["details"] = {}
            results.append(d)
        return results

    def audit_summary(self) -> dict[str, Any]:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
            sessions = conn.execute("SELECT COUNT(DISTINCT session_id) FROM audit_log").fetchone()[0]
            blocked = conn.execute(
                "SELECT COUNT(*) FROM audit_log WHERE status IN ('blocked', 'denied', 'error')"
            ).fetchone()[0]
            by_session = conn.execute(
                """
                SELECT session_id, COUNT(*) AS events, MAX(timestamp) AS last_seen
                FROM audit_log
                GROUP BY session_id
                ORDER BY MAX(id) DESC
                LIMIT 30
                """
            ).fetchall()
        return {
            "total_events": int(total),
            "sessions_count": int(sessions),
            "flagged_events": int(blocked),
            "sessions": [dict(r) for r in by_session],
        }

    @staticmethod
    def _percentile(sorted_vals: list[float], pct: float) -> float:
        if not sorted_vals:
            return 0.0
        if len(sorted_vals) == 1:
            return round(sorted_vals[0], 2)
        k = (len(sorted_vals) - 1) * (pct / 100.0)
        f = int(k)
        c = min(f + 1, len(sorted_vals) - 1)
        val = sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)
        return round(val, 2)

    def audit_analytics(self, session_id: str = "") -> dict[str, Any]:
        """Compute latency percentiles (p50/p90/p95/p99), categorization, and over-time series."""
        where = "WHERE session_id = ?" if session_id.strip() else ""
        params = (session_id.strip(),) if session_id.strip() else ()

        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT id, timestamp, event_type, status, duration_ms, details_json FROM audit_log {where} ORDER BY id ASC",
                params,
            ).fetchall()

        durations: list[float] = []
        latency_series: list[dict[str, Any]] = []
        by_type: dict[str, int] = {}
        by_status: dict[str, int] = {}
        buckets: dict[str, dict[str, int]] = {}

        for row in rows:
            etype = str(row["event_type"])
            status = str(row["status"])
            dur = float(row["duration_ms"] or 0.0)
            ts = str(row["timestamp"])
            minute_bucket = ts[:16]  # YYYY-MM-DD HH:MM

            by_type[etype] = by_type.get(etype, 0) + 1
            by_status[status] = by_status.get(status, 0) + 1

            b = buckets.setdefault(
                minute_bucket,
                {"total": 0, "prompts": 0, "tools": 0, "other": 0, "flagged": 0},
            )
            b["total"] += 1
            if etype == "prompt":
                b["prompts"] += 1
            elif etype in {"tool_call", "web_search", "browser", "mcp", "subagent"}:
                b["tools"] += 1
            else:
                b["other"] += 1
            if status in {"blocked", "denied", "error"}:
                b["flagged"] += 1

            if dur > 0:
                durations.append(dur)
                latency_series.append(
                    {
                        "id": int(row["id"]),
                        "timestamp": ts[11:19] if len(ts) >= 19 else ts,
                        "event_type": etype,
                        "duration_ms": round(dur, 2),
                    }
                )

        sorted_d = sorted(durations)
        percentiles = {
            "count": len(sorted_d),
            "avg_ms": round(sum(sorted_d) / len(sorted_d), 2) if sorted_d else 0.0,
            "p50_ms": self._percentile(sorted_d, 50),
            "p90_ms": self._percentile(sorted_d, 90),
            "p95_ms": self._percentile(sorted_d, 95),
            "p99_ms": self._percentile(sorted_d, 99),
            "max_ms": round(sorted_d[-1], 2) if sorted_d else 0.0,
        }

        over_time = [
            {"bucket": k, **v} for k, v in sorted(buckets.items())[-30:]
        ]

        return {
            "percentiles": percentiles,
            "by_type": [{"type": k, "count": v} for k, v in sorted(by_type.items(), key=lambda x: -x[1])],
            "by_status": [{"status": k, "count": v} for k, v in sorted(by_status.items(), key=lambda x: -x[1])],
            "over_time": over_time,
            "latency_series": latency_series[-60:],
        }
