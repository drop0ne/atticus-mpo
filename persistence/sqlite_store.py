"""
persistence/sqlite_store.py
────────────────────────────
SQLite session/turn repository for Atticus.

Lifecycle:
- SqliteStore is the single owner of its DB connection.
- Use as a context manager (`with SqliteStore(path) as store`) or
  call store.open() / store.close() explicitly.
- All public methods require the store to be open.
- Connection is configured with WAL mode and FK enforcement on open.

Thread safety:
- sqlite3.connect(check_same_thread=False) is used because the store is
  opened on the main thread and may be called from worker threads.
  All writes use explicit transactions; reads use autocommit.
- For this app's access pattern (one writer at a time via the UI queue),
  this is safe. A connection pool would be needed for concurrent writes.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from core.errors import PersistenceError
from core.logging_config import get_logger
from core.trace_context import trace_fields
from core.types import Role, SessionInfo, Speaker, StoredMemoryCell, Turn
from persistence.migrations import run_migrations
from services.audit_service import AuditService

log = get_logger("sqlite_store")

def _now() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds")

# Maximum turns retained in-memory per session (guards against unbounded growth).
# The DB holds the full history; this caps what is loaded into the UI list.
MAX_TURNS_IN_MEMORY: Final[int] = 2000


@dataclass(frozen=True, slots=True)
class TurnUsageReceipt:
    """Dispatch identity and reported usage; unknown amounts remain null in the audit row."""

    run_id: str
    turn_number: int
    provider: str
    model_id: str
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    complete: bool


# Compatibility for existing callers of the Bridge Auto transaction.
AutoTurnReceipt = TurnUsageReceipt


class SqliteStore:
    """
    Repository for sessions and turns.

    Usage:
        with SqliteStore(path) as store:
            sid = store.new_session("my session")
            store.append_turn(sid, turn)
    """

    def __init__(self, db_path: Path) -> None:
        self._path = db_path
        self._conn: sqlite3.Connection | None = None
        self._audit: AuditService | None = None

    # ─────────────────────────── lifecycle ───────────────────────────────────

    @property
    def audit(self) -> AuditService:
        """Return the audit service backed by this store's connection."""
        if self._audit is None:
            raise PersistenceError("Store is not open. Call open() first.")
        return self._audit

    def open(self) -> None:
        if self._conn is not None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        try:
            conn = sqlite3.connect(
                str(self._path),
                check_same_thread=False,
                timeout=10.0,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA synchronous=NORMAL")
            run_migrations(conn)
            self._conn = conn
            self._audit = AuditService(conn)
            log.info("SqliteStore opened: %s  %s", self._path, trace_fields())
        except (sqlite3.Error, OSError) as exc:
            raise PersistenceError("Failed to open database", detail=str(exc)) from exc

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
                log.info("SqliteStore closed: %s  %s", self._path, trace_fields())
            except sqlite3.Error as exc:
                log.warning("Error closing SqliteStore: %s", exc)
            finally:
                self._conn = None
                self._audit = None

    def __enter__(self) -> SqliteStore:
        self.open()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def _db(self) -> sqlite3.Connection:
        if self._conn is None:
            raise PersistenceError("Store is not open. Call open() first.")
        return self._conn

    # ─────────────────────────── sessions ────────────────────────────────────

    def new_session(
        self,
        name: str,
        objective: str = "",
        active_pack_id: str | None = None,
        parent_session_id: str | None = None,
    ) -> str:
        sid = str(uuid.uuid4())
        now = _now()
        try:
            with self._db:
                self._db.execute(
                    "INSERT INTO sessions "
                    "(id, name, objective, created_at, updated_at, active_pack_id, parent_session_id) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (sid, name, objective, now, now, active_pack_id, parent_session_id),
                )
        except sqlite3.Error as exc:
            raise PersistenceError("Failed to create session", detail=str(exc)) from exc
        log.info("Created session %s: %r parent=%s  %s", sid, name, parent_session_id, trace_fields())
        self.audit.record(
            action="session.create",
            target_type="session",
            target_id=sid,
            after_state={
                "name": name, "objective": objective,
                "active_pack_id": active_pack_id,
                "parent_session_id": parent_session_id,
            },
        )
        return sid

    def get_session(self, session_id: str) -> SessionInfo | None:
        row = self._db.execute(
            "SELECT id, name, objective, created_at, updated_at, active_pack_id,"
            " total_tokens, total_input_tokens, total_output_tokens, total_cost_usd,"
            " total_tts_cost_usd, total_tts_input_tokens, parent_session_id"
            " FROM sessions WHERE id=?",
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        return SessionInfo(**dict(row))

    def list_sessions(self) -> list[SessionInfo]:
        rows = self._db.execute(
            "SELECT id, name, objective, created_at, updated_at, active_pack_id,"
            " total_tokens, total_input_tokens, total_output_tokens, total_cost_usd,"
            " total_tts_cost_usd, total_tts_input_tokens, parent_session_id"
            " FROM sessions ORDER BY updated_at DESC"
        ).fetchall()
        return [SessionInfo(**dict(r)) for r in rows]

    def rename_session(self, session_id: str, new_name: str) -> None:
        with self._db:
            self._db.execute(
                "UPDATE sessions SET name=?, updated_at=? WHERE id=?",
                (new_name, _now(), session_id),
            )
        log.info("Renamed session %s to %r  %s", session_id, new_name, trace_fields())
        self.audit.record(
            action="session.rename",
            target_type="session",
            target_id=session_id,
            after_state={"name": new_name},
        )

    def update_session_objective(self, session_id: str, objective: str) -> None:
        with self._db:
            self._db.execute(
                "UPDATE sessions SET objective=?, updated_at=? WHERE id=?",
                (objective, _now(), session_id),
            )
        log.info("Updated objective for session %s  %s", session_id, trace_fields())
        self.audit.record(
            action="session.update_objective",
            target_type="session",
            target_id=session_id,
            after_state={"objective": objective[:200]},
        )

    def update_session_pack_id(self, session_id: str, pack_id: str | None) -> None:
        """Persist the active memory cell pack for a session."""
        with self._db:
            self._db.execute(
                "UPDATE sessions SET active_pack_id=?, updated_at=? WHERE id=?",
                (pack_id, _now(), session_id),
            )
        log.info("Updated pack_id for session %s: %r  %s", session_id, pack_id, trace_fields())
        self.audit.record(
            action="session.update_pack",
            target_type="session",
            target_id=session_id,
            after_state={"active_pack_id": pack_id},
        )

    def update_session_usage(
        self,
        session_id: str,
        *,
        total_tokens: int,
        total_input_tokens: int,
        total_output_tokens: int,
        total_cost_usd: float,
        total_tts_cost_usd: float = 0.0,
        total_tts_input_tokens: int = 0,
    ) -> None:
        with self._db:
            self._db.execute(
                "UPDATE sessions SET total_tokens=?, total_input_tokens=?, total_output_tokens=?,"
                " total_cost_usd=?, total_tts_cost_usd=?, total_tts_input_tokens=?, updated_at=?"
                " WHERE id=?",
                (
                    int(total_tokens),
                    int(total_input_tokens),
                    int(total_output_tokens),
                    float(total_cost_usd),
                    float(total_tts_cost_usd),
                    int(total_tts_input_tokens),
                    _now(),
                    session_id,
                ),
            )
        log.debug(
            "Updated usage for session %s: cost=$%.6f tokens=%d  %s",
            session_id, total_cost_usd, total_tokens, trace_fields(),
        )
        self.audit.record(
            action="session.update_usage",
            target_type="session",
            target_id=session_id,
            after_state={
                "total_tokens": total_tokens,
                "total_input_tokens": total_input_tokens,
                "total_output_tokens": total_output_tokens,
                "total_cost_usd": round(total_cost_usd, 6),
                "total_tts_cost_usd": round(total_tts_cost_usd, 6),
            },
        )

    def delete_session(self, session_id: str) -> None:
        with self._db:
            self._db.execute("DELETE FROM turns WHERE session_id=?", (session_id,))
            self._db.execute("DELETE FROM sessions WHERE id=?", (session_id,))
        log.info("Deleted session %s  %s", session_id, trace_fields())
        self.audit.record(
            action="session.delete",
            target_type="session",
            target_id=session_id,
        )

    def clear_session_turns(self, session_id: str) -> None:
        with self._db:
            self._db.execute("DELETE FROM turns WHERE session_id=?", (session_id,))
            self._db.execute(
                "UPDATE sessions SET total_tokens=0, total_input_tokens=0, total_output_tokens=0,"
                " total_cost_usd=0.0, total_tts_cost_usd=0.0, total_tts_input_tokens=0,"
                " updated_at=? WHERE id=?", (_now(), session_id)
            )
        log.info("Cleared turns for session %s  %s", session_id, trace_fields())
        self.audit.record(
            action="session.clear_turns",
            target_type="session",
            target_id=session_id,
        )

    # ─────────────────────────── turns ───────────────────────────────────────

    def _insert_turn(self, session_id: str, turn: Turn) -> None:
        self._db.execute(
            "INSERT INTO turns "
            "(session_id, speaker, role, text, created_at, token_count, plugin_name, visibility, cost_usd) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (
                session_id,
                turn.speaker.value,
                turn.role.value,
                turn.text,
                turn.created_at,
                turn.token_count,
                turn.plugin_name,
                turn.visibility,
                turn.cost_usd,
            ),
        )

    def append_turn(self, session_id: str, turn: Turn) -> None:
        try:
            with self._db:
                self._insert_turn(session_id, turn)
                self._db.execute(
                    "UPDATE sessions SET updated_at=? WHERE id=?",
                    (_now(), session_id),
                )
        except sqlite3.Error as exc:
            raise PersistenceError("Failed to append turn", detail=str(exc)) from exc
        log.debug(
            "Appended turn: session=%s speaker=%s tokens=%d cost=$%.6f  %s",
            session_id, turn.speaker.value, turn.token_count, turn.cost_usd, trace_fields(),
        )
        self.audit.record(
            action="turn.append",
            target_type="turn",
            target_id=session_id,
            after_state={
                "speaker": turn.speaker.value,
                "token_count": turn.token_count,
                "cost_usd": turn.cost_usd,
                "visibility": turn.visibility,
            },
        )

    def append_auto_response(
        self, session_id: str, turn: Turn | None, receipt: AutoTurnReceipt,
    ) -> None:
        """One owner-thread transaction for the response, counters and completion identity.

        A response with empty text can still carry billable usage. Schema 9 totals
        accumulate known contributions; the receipt distinguishes absent amounts.
        """
        key = f"{receipt.run_id}:{receipt.turn_number}"
        db = self._db
        try:
            with db:
                # The update takes the write lock before replay detection.
                if not self._apply_usage_delta(session_id, receipt):
                    raise PersistenceError("The Bridge Auto session was removed.")
                if db.execute(
                    "SELECT 1 FROM audit_log WHERE correlation_id=? "
                    "AND action='bridge_auto.record_turn' AND target_id=?",
                    (receipt.run_id, key),
                ).fetchone():
                    raise PersistenceError("This Bridge Auto turn was already recorded.")
                if turn is not None:
                    self._insert_turn(session_id, turn)
                db.execute(
                    "INSERT INTO audit_log (timestamp_utc, correlation_id, session_id, worker_id, actor, "
                    "action, target_type, target_id, after_state) VALUES (?,?,?,?,?,?,?,?,?)",
                    (_now(), receipt.run_id, session_id, receipt.run_id, "worker",
                     "bridge_auto.record_turn", "turn", key, json.dumps(asdict(receipt))),
                )
        except sqlite3.Error as exc:
            raise PersistenceError("Could not save the Bridge Auto response and usage.", detail=str(exc)) from exc

    def _apply_usage_delta(self, session_id: str, receipt: TurnUsageReceipt) -> bool:
        """Within the caller's transaction, backfill legacy totals and apply known usage."""
        updated = self._db.execute(
            "UPDATE sessions SET "
            "total_tokens=COALESCE(NULLIF(total_tokens,0), "
            "(SELECT SUM(token_count) FROM turns WHERE session_id=sessions.id),0)+?, "
            "total_output_tokens=COALESCE(NULLIF(total_output_tokens,0), "
            "(SELECT SUM(token_count) FROM turns WHERE session_id=sessions.id),0)+?, "
            "total_input_tokens=total_input_tokens+?, total_cost_usd=total_cost_usd+?, "
            "updated_at=? WHERE id=?",
            (receipt.output_tokens or 0, receipt.output_tokens or 0, receipt.input_tokens or 0,
             receipt.cost_usd or 0.0, _now(), session_id),
        )
        return updated.rowcount == 1

    def _claim_worker_receipt(
        self, parent_id: str, run_id: str, action: str, target: str, state: dict[str, object],
    ) -> bool:
        """Inside a write transaction, bind a run to one parent and reject conflicting replay."""
        db = self._db
        if not db.execute("SELECT 1 FROM sessions WHERE id=?", (parent_id,)).fetchone():
            raise PersistenceError("The worker's original parent session was removed.")
        owner = db.execute(
            "SELECT session_id FROM audit_log WHERE correlation_id=? AND action='worker.record_usage' LIMIT 1",
            (run_id,),
        ).fetchone()
        if owner is not None and owner["session_id"] != parent_id:
            raise PersistenceError("The worker run belongs to a different parent session.")
        if owner is None and action != "worker.record_usage":
            raise PersistenceError("Worker handoff requires a recorded usage receipt.")
        previous = db.execute(
            "SELECT after_state FROM audit_log WHERE correlation_id=? AND action=? AND target_id=?",
            (run_id, action, target),
        ).fetchone()
        if previous is not None:
            if json.loads(previous["after_state"]) != state:
                raise PersistenceError("Conflicting worker receipt for the same operation.")
            return False
        db.execute(
            "INSERT INTO audit_log (timestamp_utc, correlation_id, session_id, worker_id, actor, "
            "action, target_type, target_id, after_state) VALUES (?,?,?,?,?,?,?,?,?)",
            (_now(), run_id, parent_id, run_id, "worker", action, "turn", target, json.dumps(state)),
        )
        return True

    def record_worker_usage(self, parent_id: str, receipt: TurnUsageReceipt) -> bool:
        """Account for one dispatched request, independently of transcript handoff."""
        try:
            with self._db as db:
                db.execute("BEGIN IMMEDIATE")
                if not self._claim_worker_receipt(
                    parent_id, receipt.run_id, "worker.record_usage", str(receipt.turn_number), asdict(receipt),
                ):
                    return False
                self._apply_usage_delta(parent_id, receipt)
        except sqlite3.Error as exc:
            raise PersistenceError("Could not record worker usage.", detail=str(exc)) from exc
        return True

    def append_worker_handoff(self, parent_id: str, run_id: str, handoff_id: str, turn: Turn) -> bool:
        """Import staged text once. Its token and billing totals were recorded at dispatch completion."""
        state: dict[str, object] = {
            "visibility": turn.visibility, "text_sha256": hashlib.sha256(turn.text.encode()).hexdigest(),
        }
        if turn.visibility == "internal":
            handoff_id = "completion"
        action = "worker.merge" if turn.visibility == "internal" else "worker.export"
        try:
            with self._db as db:
                db.execute("BEGIN IMMEDIATE")
                if not self._claim_worker_receipt(parent_id, run_id, action, handoff_id, state):
                    return False
                self._insert_turn(parent_id, turn)
                db.execute("UPDATE sessions SET updated_at=? WHERE id=?", (_now(), parent_id))
        except sqlite3.Error as exc:
            raise PersistenceError("Could not save the worker handoff.", detail=str(exc)) from exc
        return True

    def has_unpriced_auto_turns(self, session_id: str) -> bool:
        """Does the current session total omit an Auto or interactive worker charge?"""
        return self._db.execute(
            "SELECT 1 FROM audit_log WHERE session_id=? AND action IN ('bridge_auto.record_turn','worker.record_usage') "
            "AND json_type(after_state,'$.cost_usd')='null' "
            "AND id>COALESCE((SELECT MAX(id) FROM audit_log WHERE action='session.clear_turns' "
            "AND target_id=?),0) LIMIT 1", (session_id, session_id),
        ).fetchone() is not None

    def load_turns(self, session_id: str, limit: int = MAX_TURNS_IN_MEMORY) -> list[Turn]:
        """
        Load the most recent `limit` turns for a session.
        Full history is always in the DB; this bounds memory use.
        """
        rows = self._db.execute(
            "SELECT speaker, role, text, created_at, token_count, plugin_name, visibility, cost_usd "
            "FROM ("
            "  SELECT id, speaker, role, text, created_at, token_count, plugin_name, visibility, cost_usd"
            "  FROM turns WHERE session_id=? ORDER BY id DESC LIMIT ?"
            ") sub ORDER BY id ASC",
            (session_id, limit),
        ).fetchall()
        turns = []
        for r in rows:
            try:
                turns.append(Turn(
                    speaker=Speaker(r["speaker"]),
                    role=Role(r["role"]),
                    text=r["text"],
                    created_at=r["created_at"],
                    token_count=r["token_count"] or 0,
                    session_id=session_id,
                    plugin_name=r["plugin_name"],
                    visibility=r["visibility"] or "user",
                    cost_usd=float(r["cost_usd"] or 0.0),
                ))
            except (ValueError, KeyError) as exc:
                log.warning("Skipping malformed turn row: %s", exc)
        log.info("Loaded %d turns for session %s  %s", len(turns), session_id, trace_fields())
        return turns

    # ─────────────────────────── export ──────────────────────────────────────

    def export_markdown(
        self,
        path: Path,
        turns: list[Turn],
        objective: str,
        session_name: str = "",
    ) -> None:
        header = "# Dual LLM Workbench Transcript"
        if session_name:
            header += f" — {session_name}"
        lines = [header, "", "## Objective", "", objective, "", "## Transcript", ""]
        for turn in turns:
            tag = f" `[plugin:{turn.plugin_name}]`" if turn.plugin_name else ""
            lines.append(f"### {turn.speaker.value}{tag} — {turn.created_at}")
            lines.append("")
            lines.append(turn.text)
            lines.append("")
        path.write_text("\n".join(lines), encoding="utf-8")
        log.info("Exported Markdown to %s (%d turns)  %s", path, len(turns), trace_fields())
        self.audit.record(
            action="transcript.export_markdown",
            target_type="transcript",
            detail=f"path={path}, turns={len(turns)}",
        )

    def export_jsonl(self, path: Path, turns: list[Turn]) -> None:
        with path.open("w", encoding="utf-8") as fh:
            for turn in turns:
                fh.write(json.dumps(turn.to_dict(), ensure_ascii=False) + "\n")
        log.info("Exported JSONL to %s (%d turns)  %s", path, len(turns), trace_fields())
        self.audit.record(
            action="transcript.export_jsonl",
            target_type="transcript",
            detail=f"path={path}, turns={len(turns)}",
        )

    # ─────────────────────────── stored memory cells ─────────────────────────

    def save_memory_cell(self, cell: StoredMemoryCell) -> None:
        """Persist a StoredMemoryCell to the stored_memory_cells table."""
        try:
            with self._db:
                self._db.execute(
                    "INSERT INTO stored_memory_cells "
                    "(id, session_id, source_worker_id, content, created_at, context_summary,"
                    " context_scope, context_tags_json, baseline_app_version,"
                    " baseline_framework_version, active_pack_id, parent_cell_id,"
                    " source_turn_start, source_turn_end, context_fingerprint) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        cell.id,
                        cell.session_id,
                        cell.source_worker_id,
                        cell.content,
                        cell.created_at,
                        cell.context_summary,
                        cell.context_scope,
                        json.dumps(list(cell.context_tags), ensure_ascii=False),
                        cell.baseline_app_version,
                        cell.baseline_framework_version,
                        cell.active_pack_id,
                        cell.parent_cell_id,
                        cell.source_turn_start,
                        cell.source_turn_end,
                        cell.context_fingerprint,
                    ),
                )
        except sqlite3.Error as exc:
            raise PersistenceError("Failed to save memory cell", detail=str(exc)) from exc
        log.info(
            "Saved StoredMemoryCell %s for session %s scope=%s  %s",
            cell.id, cell.session_id, cell.context_scope, trace_fields(),
        )
        self.audit.record(
            action="memory_cell.save",
            target_type="stored_memory_cell",
            target_id=cell.id,
            after_state={
                "session_id": cell.session_id,
                "source_worker_id": cell.source_worker_id,
                "content_length": len(cell.content),
                "context_scope": cell.context_scope,
                "context_tags_count": len(cell.context_tags),
                "context_fingerprint": cell.context_fingerprint,
            },
        )

    def get_memory_cells(self, session_id: str) -> list[StoredMemoryCell]:
        """Retrieve all StoredMemoryCells for a session, ordered by creation time."""
        rows = self._db.execute(
            "SELECT id, session_id, source_worker_id, content, created_at, context_summary,"
            " context_scope, context_tags_json, baseline_app_version, baseline_framework_version,"
            " active_pack_id, parent_cell_id, source_turn_start, source_turn_end, context_fingerprint "
            "FROM stored_memory_cells WHERE session_id=? ORDER BY created_at ASC",
            (session_id,),
        ).fetchall()
        cells = []
        for r in rows:
            raw_tags = r["context_tags_json"]
            try:
                parsed_tags = tuple(json.loads(raw_tags or "[]"))
            except (TypeError, json.JSONDecodeError):
                parsed_tags = ()
            cells.append(StoredMemoryCell(
                id=r["id"],
                session_id=r["session_id"],
                source_worker_id=r["source_worker_id"],
                content=r["content"],
                created_at=r["created_at"],
                context_summary=r["context_summary"] or "",
                context_scope=r["context_scope"] or "session",
                context_tags=parsed_tags,
                baseline_app_version=r["baseline_app_version"] or "",
                baseline_framework_version=r["baseline_framework_version"] or "",
                active_pack_id=r["active_pack_id"],
                parent_cell_id=r["parent_cell_id"],
                source_turn_start=r["source_turn_start"],
                source_turn_end=r["source_turn_end"],
                context_fingerprint=r["context_fingerprint"] or "",
            ))
        log.debug(
            "Loaded %d StoredMemoryCells for session %s  %s",
            len(cells), session_id, trace_fields(),
        )
        return cells
