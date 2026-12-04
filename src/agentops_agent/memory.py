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


class ContextManager:
    """Manages in-session message history and context window compaction."""

    def __init__(self, max_context_tokens: int = 32_000, keep_recent: int = 10) -> None:
        self.max_context_tokens = max_context_tokens
        self.keep_recent = keep_recent

    def estimate(self, messages: list[dict[str, Any]]) -> int:
        return estimate_tokens(messages)

    def needs_compaction(self, messages: list[dict[str, Any]]) -> bool:
        return self.estimate(messages) > int(self.max_context_tokens * 0.8)

    def compact(
        self,
        messages: list[dict[str, Any]],
        summary_fn: Callable[[str], str] | None = None,
    ) -> tuple[list[dict[str, Any]], str]:
        """Compact older messages into a summary while preserving system prompt & recent turns."""
        if len(messages) <= self.keep_recent + 1:
            return messages, "Context is already compact."

        system_msgs = [m for m in messages[:1] if m.get("role") == "system"]
        body = messages[len(system_msgs) :]

        # Choose a safe split index so we never orphan a 'tool' message from its assistant tool_calls.
        split_idx = max(0, len(body) - self.keep_recent)
        while split_idx < len(body) and body[split_idx].get("role") == "tool":
            split_idx += 1

        if split_idx <= 1:
            return messages, "Not enough older turns to compact."

        older = body[:split_idx]
        recent = body[split_idx:]

        transcript_lines: list[str] = []
        for m in older:
            role = m.get("role", "unknown").upper()
            content = str(m.get("content") or "").strip()
            if len(content) > 400:
                content = content[:400] + "..."
            if m.get("tool_calls"):
                names = [tc.get("function", {}).get("name", "?") for tc in m["tool_calls"]]
                transcript_lines.append(f"{role} called tools: {', '.join(names)}")
            elif content:
                transcript_lines.append(f"{role}: {content}")

        raw_transcript = "\n".join(transcript_lines)
        if summary_fn is not None:
            try:
                summary_text = summary_fn(raw_transcript)
            except Exception:  # noqa: BLE001
                summary_text = self._fallback_summary(transcript_lines)
        else:
            summary_text = self._fallback_summary(transcript_lines)

        compacted_msg = {
            "role": "system",
            "content": f"[Compacted Earlier Conversation Summary]\n{summary_text}",
        }
        new_messages = [*system_msgs, compacted_msg, *recent]
        before = self.estimate(messages)
        after = self.estimate(new_messages)
        return new_messages, f"Compacted {len(older)} messages (~{before:,} -> ~{after:,} tokens)."

    @staticmethod
    def _fallback_summary(lines: list[str]) -> str:
        if len(lines) <= 20:
            return "\n".join(lines)
        return "\n".join(lines[:10] + [f"... ({len(lines) - 20} earlier entries omitted) ..."] + lines[-10:])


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
