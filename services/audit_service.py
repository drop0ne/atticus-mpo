"""
services/audit_service.py
─────────────────────────
Durable audit trail for major state mutations.

Records are written to the ``audit_log`` table (schema v7) with
correlation context from :mod:`core.trace_context`.  This complements
standard structured logging: file/console logs carry high-volume
operational detail; audit records focus on major mutation checkpoints
for post-incident reconstruction and lineage queries.

Thread safety: the service accepts a sqlite3.Connection opened with
``check_same_thread=False``.  All writes use explicit transactions.
For the single-writer access pattern of this app, this is safe.

Usage:
    audit = AuditService(conn)
    audit.record(
        action="session.create",
        target_type="session",
        target_id=sid,
        after_state={"name": name, "objective": obj},
    )
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from core.logging_config import get_logger
from core.trace_context import current_trace, trace_fields
from core.types import now_iso

log = get_logger("audit_service")


class AuditService:
    """Writes durable audit records to the ``audit_log`` table."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        log.info("AuditService initialized  %s", trace_fields())

    def record(
        self,
        *,
        action: str,
        target_type: str,
        target_id: str | None = None,
        before_state: dict[str, Any] | str | None = None,
        after_state: dict[str, Any] | str | None = None,
        detail: str | None = None,
    ) -> None:
        """Write a single audit record.

        Trace context (correlation_id, session_id, worker_id, actor)
        is read automatically from the current thread/task context.
        """
        ctx = current_trace()
        before_json = _serialize(before_state)
        after_json = _serialize(after_state)

        try:
            with self._conn:
                self._conn.execute(
                    "INSERT INTO audit_log "
                    "(timestamp_utc, correlation_id, session_id, worker_id, actor, "
                    " action, target_type, target_id, before_state, after_state, detail) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        now_iso(),
                        ctx.correlation_id,
                        ctx.session_id,
                        ctx.worker_id,
                        ctx.actor,
                        action,
                        target_type,
                        target_id,
                        before_json,
                        after_json,
                        detail,
                    ),
                )
        except sqlite3.Error:
            # Audit writes must not crash the application.
            # Log the failure and continue.
            log.warning(
                "Failed to write audit record: action=%s target=%s/%s",
                action, target_type, target_id,
                exc_info=True,
            )

    def query(
        self,
        *,
        action: str | None = None,
        session_id: str | None = None,
        correlation_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Query audit records with optional filters."""
        log.debug("query: action=%s session_id=%s limit=%d  %s", action, session_id, limit, trace_fields())
        clauses: list[str] = []
        params: list[str | int] = []
        if action is not None:
            clauses.append("action = ?")
            params.append(action)
        if session_id is not None:
            clauses.append("session_id = ?")
            params.append(session_id)
        if correlation_id is not None:
            clauses.append("correlation_id = ?")
            params.append(correlation_id)

        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit)

        rows = self._conn.execute(
            f"SELECT * FROM audit_log{where} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
        return [dict(row) for row in rows]


def _serialize(value: dict[str, Any] | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, default=str, ensure_ascii=False)
