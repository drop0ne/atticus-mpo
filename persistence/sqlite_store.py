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

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Final, cast

from core.errors import PersistenceError
from core.logging_config import get_logger
from core.measurements import add_cost_usd, measured_tokens, valid_cost
from core.trace_context import trace_fields
from core.types import Role, SessionInfo, Speaker, StoredMemoryCell, Turn
from core.worker_delivery import WorkerDelivery, WorkerIdentity
from persistence.migrations import run_migrations
from persistence.response_usage import ResponseCharge
from persistence.worker_receipts import (
    check_delivery,
    pending_charges,
    pending_states,
    usage_digest,
    usage_rows,
    validate_totals,
    validate_usage,
    verified_history,
    verify_turn,
    worker_origins,
    write_receipt,
    write_reset,
)
from services.audit_service import AuditService
from services.formatting import exportable_turns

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
        self._pending = pending_charges(db_path)
        self._unsaved = self._pending.entries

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
            conn.create_function("add_cost_usd", 2, add_cost_usd, deterministic=True)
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

    def add_tts_usage(self, session_id: str, inputs: int, cost: float) -> SessionInfo:
        """Add only this estimate to the current balance, including any peer settlements."""
        if measured_tokens(inputs) is None or not valid_cost(cost):
            raise PersistenceError("Invalid speech estimate.")
        charge = ResponseCharge("speech:" + uuid.uuid4().hex, inputs, 0, cost)
        with self._response_transaction(session_id, charge):
            info = self._apply_tts_delta(session_id, charge)
        self.audit.record(
            action="session.update_usage", target_type="session", target_id=session_id,
            after_state={
                "total_tokens": info.total_tokens, "total_input_tokens": info.total_input_tokens,
                "total_output_tokens": info.total_output_tokens, "total_cost_usd": round(info.total_cost_usd, 6),
                "total_tts_cost_usd": round(info.total_tts_cost_usd, 6),
            },
        )
        return info

    def _apply_tts_delta(self, parent: str, charge: ResponseCharge) -> SessionInfo:
        # Speech has separate token counters. Never infer a charge from an
        # existing TTS total or replace the conversation's input/output counts.
        changed = self._db.execute(
            "UPDATE sessions SET total_tts_input_tokens=total_tts_input_tokens+?,"
            " total_tts_cost_usd=add_cost_usd(total_tts_cost_usd,?),"
            " total_cost_usd=add_cost_usd(total_cost_usd,?), updated_at=? WHERE id=?",
            (charge.input_tokens, charge.cost_usd, charge.cost_usd, _now(), parent),
        )
        info = self.get_session(parent)
        if (changed.rowcount != 1 or info is None or measured_tokens(info.total_tts_input_tokens) is None
                or not valid_cost(info.total_tts_cost_usd) or not valid_cost(info.total_cost_usd)):
            raise PersistenceError("Cannot confirm speech usage.")
        return info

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
        self.history_epoch(session_id)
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
        with self._pending.lock:
            if session_id in self._pending.manual:
                raise PersistenceError("Wait for the current request to finish before deleting.")
            with self._db:
                self._db.execute("DELETE FROM turns WHERE session_id=?", (session_id,))
                self._db.execute("DELETE FROM sessions WHERE id=?", (session_id,))
        log.info("Deleted session %s  %s", session_id, trace_fields())
        self.audit.record(
            action="session.delete",
            target_type="session",
            target_id=session_id,
        )

    def _resolve_reset(self, parent: str) -> bool:
        """Resolve a lost commit reply under the shared file lock, without a second clear."""
        attempt = self._pending.uncertain.get(parent)
        if attempt is None:
            return False
        try:
            # Neither an empty transcript nor a previous reset proves this
            # transaction. Refuse a stale cursor or an uncommitted snapshot.
            with self._accounting_snapshot() as db:
                committed = db.execute(
                    "SELECT 1 FROM audit_log WHERE action='session.clear_turns' "
                    "AND target_type='session' AND target_id=? AND detail=?",
                    (parent, attempt),
                ).fetchone() is not None
        except PersistenceError as exc:
            raise PersistenceError(
                "Session reset outcome is unknown. Restore database access and reload before continuing.",
            ) from exc
        if committed:
            self._pending.clear(parent)
        del self._pending.uncertain[parent]
        return committed

    def history_epoch(self, parent: str) -> int:
        """Local cache generation for this file and parent, shared across store objects."""
        with self._pending.lock:
            self._resolve_reset(parent)
            return self._pending.epochs.get(parent, 0)

    def load_history(self, parent: str) -> tuple[int, list[Turn]]:
        """Never stamp an old reader's pre-reset snapshot with a new generation."""
        with self._pending.lock:
            epoch = self.history_epoch(parent)
            if epoch:
                with self._accounting_snapshot():
                    return epoch, self.load_turns(parent)
            return epoch, self.load_turns(parent)

    def has_previous_reset(self, parent: str) -> bool:
        """A frozen Worker plan can outlive every store for the file."""
        with self._pending.lock, self._accounting_snapshot() as db:
            return db.execute(
                "SELECT 1 FROM audit_log WHERE action='session.clear_turns' AND target_id=? LIMIT 1",
                (parent,),
            ).fetchone() is not None

    def hold_worker(self, owner: WorkerIdentity) -> None:
        with self._pending.lock:
            self._resolve_reset(owner.parent_id)
            if owner.run_id in self._pending.live:
                raise PersistenceError("Worker execution already owned.")
            self._pending.live[owner.run_id] = owner

    def release_worker(self, owner: WorkerIdentity) -> None:
        with self._pending.lock:
            if self._pending.live.get(owner.run_id) is owner:
                del self._pending.live[owner.run_id]

    def clear_session_turns(self, session_id: str) -> None:
        # Serialize with posting and settlement. Only forgive the memory ledger
        # after the reset and every retired identity have committed together.
        with self._pending.lock:
            if session_id in self._pending.uncertain:
                self._resolve_reset(session_id)
                raise PersistenceError("Previous reset reconciled. Reload and review before clearing again.")
            if any(owner.parent_id == session_id for owner in self._pending.live.values()):
                raise PersistenceError("Cannot reset while a Worker is active. Finish or discard it first.")
            if session_id in self._pending.manual:
                raise PersistenceError("Wait for the current request to finish before resetting.")
            runs = {run for parent, run, _ in self._unsaved if parent == session_id}
            if self._db.in_transaction:
                raise PersistenceError("Cannot reset within another transaction.")
            attempt = uuid.uuid4().hex
            committing = False
            try:
                with self._db as db:
                    db.execute("BEGIN IMMEDIATE")
                    db.execute("DELETE FROM turns WHERE session_id=?", (session_id,))
                    updated = db.execute(
                        "UPDATE sessions SET total_tokens=0, total_input_tokens=0, total_output_tokens=0,"
                        " total_cost_usd=0.0, total_tts_cost_usd=0.0, total_tts_input_tokens=0,"
                        " updated_at=? WHERE id=?", (_now(), session_id),
                    )
                    # The Tk delete path clears the view after deleting the parent.
                    if updated.rowcount != 1 and db.execute(
                        "SELECT 1 FROM sessions WHERE id=?", (session_id,),
                    ).fetchone():
                        raise PersistenceError("The session reset did not update its parent.")
                    write_reset(db, _now(), session_id, runs, attempt)
                    if db.execute(
                        "SELECT 1 FROM turns WHERE session_id=? UNION ALL "
                        "SELECT 1 FROM sessions WHERE id=? AND (total_tokens!=0 OR total_input_tokens!=0 "
                        "OR total_output_tokens!=0 OR total_cost_usd!=0 OR total_tts_cost_usd!=0 "
                        "OR total_tts_input_tokens!=0) LIMIT 1", (session_id, session_id),
                    ).fetchone():
                        raise PersistenceError("Session history or totals could not be cleared.")
                    committing = True
            except sqlite3.Error as exc:
                # SQLite can report an interruption after the commit is durable.
                # Leave the guard in place if the follow-up read also fails.
                if committing:
                    self._pending.uncertain[session_id] = attempt
                    if self._resolve_reset(session_id):
                        return
                raise PersistenceError("Could not clear session history.", detail=str(exc)) from exc
            self._pending.clear(session_id)
        log.info("Cleared turns for session %s  %s", session_id, trace_fields())

    # ─────────────────────────── turns ───────────────────────────────────────

    def _insert_turn(self, session_id: str, turn: Turn) -> sqlite3.Cursor:
        return self._db.execute(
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

    def append_turn(self, session_id: str, turn: Turn, *, verify_legacy_worker: bool = False) -> None:
        self.history_epoch(session_id)
        try:
            with self._db:
                inserted = self._insert_turn(session_id, turn)
                updated = self._db.execute(
                    "UPDATE sessions SET updated_at=? WHERE id=?",
                    (_now(), session_id),
                )
                if verify_legacy_worker:
                    if turn.session_id != session_id or inserted.rowcount != 1 or updated.rowcount != 1:
                        raise PersistenceError("Could not confirm the original Worker parent or turn.")
                    verify_turn(self._db, inserted.lastrowid, session_id, turn)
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

    @staticmethod
    def _auto_charge(receipt: AutoTurnReceipt) -> ResponseCharge:
        return ResponseCharge(
            f"auto:{receipt.run_id}:{receipt.turn_number}", receipt.input_tokens, receipt.output_tokens,
            receipt.cost_usd, auto_digest=usage_digest(asdict(receipt)),
        )

    def hold_failed_auto(self, session_id: str, receipt: AutoTurnReceipt) -> None:
        """Also protect a measured terminal if the service failed before reaching SQLite."""
        with self._pending.lock:
            self._pending.remember_response(session_id, self._auto_charge(receipt))

    def hold_failed_manual(
        self, session_id: str, inputs: int, outputs: int, cost: float,
    ) -> None:
        """The response was measured but a read failed before the ordinary append."""
        with self._pending.lock:
            self._pending.remember_response(session_id, ResponseCharge.manual(inputs, outputs, cost, None))

    @contextmanager
    def _response_transaction(
        self, parent: str, charge: ResponseCharge,
    ) -> Iterator[sqlite3.Connection]:
        """Resolve an interrupted COMMIT by its exact attempt. Never repeat the response."""
        with self._pending.lock:
            self._resolve_reset(parent)
            if charge.key in self._pending.responses.get(parent, {}):
                raise PersistenceError("This response is pending billing reconciliation.")
            committing = duplicate = False
            try:
                with self._accounting_snapshot() as db:
                    if charge.auto_digest is not None:
                        key = charge.key.removeprefix("auto:")
                        duplicate = bool(db.execute(
                            "SELECT 1 FROM audit_log WHERE (action='bridge_auto.record_turn' AND target_id=?) "
                            "OR (action='session.record_usage' AND target_id IN (?,?)) LIMIT 1",
                            (key, charge.key, "recovery:" + key),
                        ).fetchone())
                        if duplicate:
                            raise PersistenceError("This Bridge Auto turn was already recorded.")
                    yield db
                    charge.write(db, parent)
                    committing = True
            except PersistenceError as exc:
                if duplicate:
                    raise
                if committing:
                    try:
                        with self._accounting_snapshot() as db:
                            if charge.recorded(db, parent):
                                return
                    except PersistenceError:
                        pass  # A fresh connection can reconcile this attempt later.
                self._pending.remember_response(parent, charge)
                raise PersistenceError(
                    "Response usage is unresolved. Finite paid requests are on hold.", detail=str(exc),
                ) from exc

    def retry_response_usage(self, parent: str) -> None:
        """Reconcile only the original measurements. Never insert or re-acknowledge a turn."""
        with self._pending.lock:
            self._resolve_reset(parent)
            for charge in tuple(self._pending.responses.get(parent, {}).values()):
                with self._accounting_snapshot() as db:
                    if not charge.recorded(db, parent):
                        if charge.cost_usd is None:
                            raise PersistenceError("The reported usage has no confirmed cost.")
                        if charge.auto_digest is not None and db.execute(
                            "SELECT 1 FROM audit_log WHERE action IN ('bridge_auto.record_turn','bridge_auto.commitment') "
                            "AND target_id=?", (charge.key.removeprefix("auto:"),),
                        ).fetchone():
                            raise PersistenceError("Cannot reconcile conflicting Auto usage.")
                        if charge.key.startswith("speech:"):
                            self._apply_tts_delta(parent, charge)
                        else:
                            row = self._apply_usage_delta(parent, charge.input_tokens, charge.output_tokens,
                                                          charge.cost_usd, charge.previous_tokens)
                            if row is None:
                                raise PersistenceError("The original parent session was removed.")
                            validate_totals(row)
                        charge.write(db, parent, recovery=True)
                self._pending.settled_response(parent, charge)

    def append_auto_response(
        self, session_id: str, turn: Turn | None, receipt: AutoTurnReceipt,
    ) -> None:
        """Save the response, counters, confirmation and attempt in one transaction."""
        key = f"{receipt.run_id}:{receipt.turn_number}"
        with self._response_transaction(session_id, self._auto_charge(receipt)) as db:
            row = self._apply_usage_delta(session_id, receipt.input_tokens, receipt.output_tokens, receipt.cost_usd)
            if row is None:
                raise PersistenceError("The Bridge Auto session was removed.")
            validate_totals(row)
            if turn is not None and self._insert_turn(session_id, turn).rowcount != 1:
                raise PersistenceError("The Bridge Auto response was not saved.")
            state = asdict(receipt)
            saved = db.execute(
                "INSERT INTO audit_log (timestamp_utc, correlation_id, session_id, worker_id, actor, "
                "action, target_type, target_id, after_state, detail) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (_now(), receipt.run_id, session_id, receipt.run_id, "worker",
                 "bridge_auto.record_turn", "turn", key, json.dumps(state), "bridge_auto.commitment"),
            )
            if saved.rowcount != 1 or saved.lastrowid is None:
                raise PersistenceError("Bridge Auto receipt was not saved.")
            write_receipt(db, _now(), session_id, receipt.run_id, "bridge_auto.commitment", key,
                          {"receipt_id": saved.lastrowid, "sha256": usage_digest(state)})

    def hold_manual(self, session_id: str) -> None:
        """Keep the period stable from history capture until request completion."""
        with self._pending.lock:
            self._resolve_reset(session_id)
            if session_id in self._pending.manual:
                raise ValueError("Wait for the current request to finish.")
            # A deletion may have won before the guard was acquired. Never
            # authorize outgoing history from a removed or stale parent view.
            with self._accounting_snapshot() as db:
                if db.execute("SELECT 1 FROM sessions WHERE id=?", (session_id,)).fetchone() is None:
                    raise PersistenceError("The selected session was removed.")
            self._pending.manual.add(session_id)

    def release_manual(self, session_id: str) -> None:
        with self._pending.lock:
            self._pending.manual.discard(session_id)

    @contextmanager
    def manual_usage(
        self, session_id: str, input_tokens: int, output_tokens: int, cost_usd: float,
        previous_tokens: int | None,
    ) -> Iterator[None]:
        """Serialize a local append and its usage against same-file Worker settlement.

        Without this lock a Worker could count the just-appended response
        during legacy token backfill and the ordinary update count it again.
        The caller retains its existing best-effort assistant append behavior.
        """
        with self._pending.lock:
            try:
                self._resolve_reset(session_id)
                session = self.get_session(session_id)
            except (sqlite3.Error, PersistenceError):
                self.hold_failed_manual(session_id, input_tokens, output_tokens, cost_usd)
                raise
            if session is None:
                raise PersistenceError("The active session was removed.")
            yield
            charge = ResponseCharge.manual(input_tokens, output_tokens, cost_usd, previous_tokens)
            with self._response_transaction(session_id, charge) as db:
                prior = db.execute(
                    "SELECT total_tokens,total_input_tokens,total_output_tokens,total_cost_usd,"
                    "total_tts_cost_usd FROM sessions WHERE id=?", (session_id,),
                ).fetchone()
                if prior is None:
                    raise PersistenceError("The active session was removed.")
                validate_totals(prior)
                row = self._apply_usage_delta(session_id, input_tokens, output_tokens, cost_usd, previous_tokens)
                if row is None:
                    raise PersistenceError("The session usage was not recorded.")
                validate_totals(row)
            self.audit.record(
                action="session.update_usage", target_type="session", target_id=session_id,
                after_state={**dict(row), "total_cost_usd": round(row["total_cost_usd"], 6),
                             "total_tts_cost_usd": round(prior["total_tts_cost_usd"], 6)},
            )

    def _apply_usage_delta(
        self, session_id: str, input_tokens: int | None, output_tokens: int | None,
        cost_usd: float | None, previous_tokens: int | None = None,
    ) -> sqlite3.Row | None:
        """Use pre-append tokens if the ordinary response is already in turns."""
        # A prior failed ordinary delta may already have added a transcript
        # row. Do not backfill its output again on a later post or recovery.
        for held in self._pending.responses.get(session_id, {}).values():
            if held.previous_tokens is not None:
                previous_tokens = held.previous_tokens
                break
        updated = self._db.execute(
            "UPDATE sessions SET "
            "total_tokens=COALESCE(NULLIF(total_tokens,0), ?, "
            "(SELECT SUM(token_count) FROM turns WHERE session_id=sessions.id),0)+?, "
            "total_output_tokens=COALESCE(NULLIF(total_output_tokens,0), ?, "
            "(SELECT SUM(token_count) FROM turns WHERE session_id=sessions.id),0)+?, "
            "total_input_tokens=total_input_tokens+?, total_cost_usd=add_cost_usd(total_cost_usd,?), "
            "updated_at=? WHERE id=? RETURNING total_tokens,total_input_tokens,total_output_tokens,total_cost_usd",
            (previous_tokens, output_tokens or 0, previous_tokens, output_tokens or 0,
             input_tokens or 0, cost_usd or 0.0, _now(), session_id),
        )
        row: sqlite3.Row | None = updated.fetchone()
        return row

    @contextmanager
    def _accounting_snapshot(self) -> Iterator[sqlite3.Connection]:
        """Refuse explicit transactions and stale implicit WAL snapshots.

        An unfinished cursor can pin older data even when in_transaction is
        false. IMMEDIATE catches that case before a bind or spending decision.
        The caller releases both locks before dispatch or acknowledgement.
        """
        db = self._db
        if db.in_transaction:
            raise PersistenceError("Cannot verify accounting within another transaction.")
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        except sqlite3.Error as exc:
            raise PersistenceError("Cannot verify current accounting.", detail=str(exc)) from exc

    def bind_worker_execution(self, owner: WorkerIdentity) -> None:
        """Register the frozen plan before dispatch, without retaining the Worker."""
        with self._pending.lock:
            self._resolve_reset(owner.parent_id)
            self._pending.check_parent(owner.parent_id, owner.run_id)
            if owner.run_id in self._pending.executions or any(k[1] == owner.run_id for k in self._unsaved):
                raise PersistenceError("Worker execution already owned or awaiting recovery.")
            # A newly constructed plan must not displace an earlier run, even
            # if a subsequent read outage would temporarily hide its receipts.
            with self._accounting_snapshot() as db:
                if db.execute(
                    "SELECT 1 FROM audit_log WHERE correlation_id=? "
                    "AND action IN ('worker.record_usage','worker.pending_usage','worker.retire') LIMIT 1", (owner.run_id,),
                ).fetchone():
                    raise PersistenceError("Worker execution already has durable accounting evidence.")
            self._pending.executions[owner.run_id] = owner

    def record_worker_usage(
        self, parent_id: str, receipt: TurnUsageReceipt, *, owner: WorkerIdentity | None = None,
        source: str | None = None,
    ) -> bool:
        """Account once. Only the owner can supply a commitment to a finalized source."""
        state = asdict(receipt)
        validate_usage(state)
        run = receipt.run_id
        if owner is not None:
            if ((owner.parent_id, owner.run_id, owner.provider, owner.model_id)
                    != (parent_id, run, receipt.provider, receipt.model_id)
                    or not owner.chunk_id or receipt.complete != bool(source and source.strip())):
                raise PersistenceError("Worker usage does not match the dispatched source.")
            state.update(owner.commitment(source))
        elif source is not None:
            raise PersistenceError("Worker response lacks an execution identity.")
        with self._pending.lock:
            self._resolve_reset(parent_id)
            bound = self._pending.executions.get(run)
            if bound is not None and owner is not bound:
                raise PersistenceError("Worker charge does not belong to the active execution.")
            return self._save_worker_usage(parent_id, receipt, state, remember_failure=owner is not None,
                                           bound=bound is not None)

    def _save_worker_usage(
        self, parent_id: str, receipt: TurnUsageReceipt, state: dict[str, object], *, remember_failure: bool,
        bound: bool = False,
    ) -> bool:
        run, number = receipt.run_id, receipt.turn_number
        key = (parent_id, run, str(number))
        pending = dict(state, complete=False, source_sha256=None)
        failure: Exception | None = None
        try:
            with self._db as db:
                db.execute("BEGIN IMMEDIATE")
                self._pending.check_parent(parent_id, run)
                rows = usage_rows(db, parent_id, run)
                if 1 <= number <= len(rows):
                    posted = rows[number - 1]
                    matched_retry = (not remember_failure and self._unsaved.get(key) == state
                                     and self._pending.attempts.get(key) == usage_digest(posted))
                    if posted != state and not matched_retry:
                        raise PersistenceError("Conflicting worker receipt for the same operation.")
                    return False
                if number != len(rows) + 1 or (rows and (
                    rows[-1].get("complete") is not True
                    or any(rows[-1].get(k) != state.get(k)
                           for k in ("provider", "model_id", "chunk_id", "objective_sha256"))
                )):
                    raise PersistenceError("Conflicting Worker dispatch sequence.")
                if db.execute("SELECT 1 FROM audit_log WHERE correlation_id=? AND action='worker.merge'",
                              (run,)).fetchone():
                    raise PersistenceError("Worker is already finalized.")
                # An outstanding measurement may be settled only with the same evidence.
                queued = pending_states(db, parent_id, self._unsaved, run=run)
                if key in queued:
                    # Compare a direct retry with the original commitment before
                    # stripping its source. Recovery itself carries only billing.
                    attempt = self._pending.attempts.get(key)
                    if queued[key] != pending or (
                        remember_failure and attempt is not None and attempt != usage_digest(state)
                    ):
                        raise PersistenceError("Conflicting pending Worker charge.")
                    state = queued[key]
                    remember_failure = False  # Existing evidence already protects this operation.
                db.execute("SAVEPOINT worker_post")
                try:
                    self._post_worker_usage(db, parent_id, receipt, state)
                except (sqlite3.Error, PersistenceError) as exc:
                    if not remember_failure:
                        raise
                    # Keep the write lock between a failed post and the pending
                    # record so a second connection cannot claim the run in between.
                    failure = exc
                    db.execute("ROLLBACK TO worker_post")
                    write_receipt(db, _now(), parent_id, run, "worker.pending_usage", key[2], pending)
        except (sqlite3.Error, PersistenceError) as exc:
            # The original owner can drain a measured completion after close().
            # Accessing _db then raises a store error before SQLite is entered.
            # Only the still-live, pre-bound run can establish this obligation.
            closed_owner = bound and run in self._pending.live and self._conn is None
            if remember_failure and (failure is not None or isinstance(exc, sqlite3.Error) or closed_owner):
                self._pending.check_parent(parent_id, run)
                # A failed post already passed the locked checks. Earlier faults
                # require either the pre-dispatch binding or a readable ledger.
                retain = failure is not None or bound
                if not retain:
                    try:
                        existing = usage_rows(self._db, parent_id, run)
                        outstanding = pending_states(self._db, parent_id, self._unsaved, run=run)
                    except sqlite3.Error as read_error:
                        raise PersistenceError("Could not establish Worker ownership.") from read_error
                    retain = number == len(existing) + 1 and key not in outstanding
                if retain:
                    self._pending.remember(key, state)
                    log.error("Worker accounting recovery is available only in this process.")
            if isinstance(exc, PersistenceError):
                raise
            raise PersistenceError("Could not record worker usage.", detail=str(exc)) from exc
        if failure is not None:
            raise PersistenceError("Worker charge remains pending.") from failure
        self._pending.settled(key)
        return True

    def _post_worker_usage(
        self, db: sqlite3.Connection, parent_id: str, receipt: TurnUsageReceipt, state: dict[str, object],
    ) -> None:
        # Reject damage before SQLite can coerce text to zero or offset a negative balance.
        validate_totals(db.execute(
            "SELECT total_tokens,total_input_tokens,total_output_tokens,total_cost_usd FROM sessions WHERE id=?",
            (parent_id,),
        ).fetchone())
        expected = self._apply_usage_delta(parent_id, receipt.input_tokens, receipt.output_tokens, receipt.cost_usd)
        if expected is None:
            raise PersistenceError("Worker usage counters were not saved.")
        validate_totals(expected)
        write_receipt(db, _now(), parent_id, receipt.run_id, "worker.record_usage", str(receipt.turn_number), state)
        actual = db.execute(
            "SELECT total_tokens,total_input_tokens,total_output_tokens,total_cost_usd FROM sessions WHERE id=?",
            (parent_id,),
        ).fetchone()
        if actual is None:
            raise PersistenceError("Worker parent no longer exists.")
        validate_totals(actual)
        if actual != expected:
            raise PersistenceError("Worker usage totals could not be confirmed.")

    def retry_worker_usage(self, parent: str) -> None:
        """Retry billing only, without provider dispatch, output delivery or duplicate charges."""
        with self._pending.lock:
            self._resolve_reset(parent)
            pending = pending_states(self._db, parent, self._unsaved)
            for key, state in pending.items():
                # pending_states has checked the exact JSON types, binding and delivery prohibition.
                receipt = TurnUsageReceipt(
                    key[1], cast(int, state["turn_number"]), cast(str, state["provider"]), cast(str, state["model_id"]),
                    cast(int | None, state["input_tokens"]), cast(int | None, state["output_tokens"]),
                    cast(float | None, state["cost_usd"]), False,
                )
                self._save_worker_usage(parent, receipt, state, remember_failure=False)
                self._pending.settled(key)

    def append_worker_handoff(
        self, parent_id: str, run_id: str, handoff_id: str, turn: Turn, *, delivery: WorkerDelivery | None = None,
    ) -> bool:
        """Verify the committed source and deliver once under the same write lock."""
        try:
            with self._pending.lock, self._db as db:
                self._resolve_reset(parent_id)
                db.execute("BEGIN IMMEDIATE")
                self._pending.check_parent(parent_id, run_id)
                if any(k[1] == run_id for k in self._unsaved):
                    raise PersistenceError("Worker accounting remains unresolved.")
                pending = check_delivery(db, parent_id, run_id, handoff_id, turn, delivery)
                if pending is None:
                    return False
                action, target, state = pending
                inserted = self._insert_turn(parent_id, turn)
                if inserted.rowcount != 1 or inserted.lastrowid is None:
                    raise PersistenceError("Worker output was not stored.")
                state["turn_id"] = inserted.lastrowid
                updated = db.execute("UPDATE sessions SET updated_at=? WHERE id=?", (_now(), parent_id))
                if updated.rowcount != 1:
                    raise PersistenceError("Worker parent update failed.")
                write_receipt(db, _now(), parent_id, run_id, action, target, state)
                verify_turn(db, inserted.lastrowid, parent_id, turn)
        except sqlite3.Error as exc:
            raise PersistenceError("Could not save the worker handoff.", detail=str(exc)) from exc
        return True

    def has_unpriced_worker_turns(self, session_id: str) -> bool:
        return self.has_unpriced_auto_turns(session_id)

    def has_unpriced_auto_turns(self, session_id: str, *, expected: AutoTurnReceipt | None = None) -> bool:
        return self.verified_spend(session_id, expected=(expected,) if expected else ()) is None

    def verified_spend(
        self, session_id: str, *, expected: tuple[AutoTurnReceipt, ...] = (),
    ) -> Fraction | None:
        """One decision point for pending memory, confirmed charges and stored balance."""
        with self._pending.lock:
            try:
                self._resolve_reset(session_id)
                if session_id in self._pending.responses or any(k[0] == session_id for k in self._unsaved):
                    return None
                with self._accounting_snapshot() as db:
                    return verified_history(db, session_id, tuple(asdict(item) for item in expected))
            except PersistenceError:
                return None

    def load_turns(self, session_id: str, limit: int = MAX_TURNS_IN_MEMORY) -> list[Turn]:
        """
        Load the most recent `limit` turns for a session.
        Full history is always in the DB; this bounds memory use.
        """
        rows = self._db.execute(
            "SELECT id, speaker, role, text, created_at, token_count, plugin_name, visibility, cost_usd "
            "FROM ("
            "  SELECT id, speaker, role, text, created_at, token_count, plugin_name, visibility, cost_usd"
            "  FROM turns WHERE session_id=? ORDER BY id DESC LIMIT ?"
            ") sub ORDER BY id ASC",
            (session_id, limit),
        ).fetchall()
        origins = worker_origins(self._db, session_id, rows)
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
                    worker_origin=origins.get(r["id"], ""),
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
        turns = exportable_turns(turns)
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
        path.write_text("\n".join(lines), encoding="utf-8", newline="")
        log.info("Exported Markdown to %s (%d turns)  %s", path, len(turns), trace_fields())
        self.audit.record(
            action="transcript.export_markdown",
            target_type="transcript",
            detail=f"path={path}, turns={len(turns)}",
        )

    def export_jsonl(self, path: Path, turns: list[Turn]) -> None:
        turns = exportable_turns(turns)
        with path.open("w", encoding="utf-8", newline="") as fh:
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
