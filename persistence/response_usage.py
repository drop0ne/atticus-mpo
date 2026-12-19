"""Content-free accounting attempts for ordinary and Auto completions."""
from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass

from core.errors import PersistenceError
from core.trace_context import current_trace
from core.types import now_iso


@dataclass(frozen=True, slots=True)
class ResponseCharge:
    """A bill can be reconciled without retaining the reply or its controller."""

    key: str
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    previous_tokens: int | None = None
    auto_digest: str | None = None

    @classmethod
    def manual(cls, inputs: int, outputs: int, cost: float, previous: int | None) -> ResponseCharge:
        return cls("manual:" + uuid.uuid4().hex, inputs, outputs, cost, previous)

    def _marker(self, recovery: bool) -> tuple[str, str]:
        # A successful Auto transaction already has a bill. Witness its identity,
        # without adding the same cost twice. A failed one may recover only money
        # and tokens, never a turn, an acknowledgement or a right to continue.
        target = self.key
        if self.auto_digest is not None:
            key = self.key.removeprefix("auto:")
            if not recovery:
                return target, json.dumps({"auto_target": key, "sha256": self.auto_digest})
            target = "recovery:" + key
        return target, json.dumps({"input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                                   "cost_usd": self.cost_usd})

    def recorded(self, db: sqlite3.Connection, parent: str) -> bool:
        """Check the exact attempt in the caller's fresh write snapshot."""
        target, state = self._marker(False)
        retry, billing = self._marker(True)
        rows = db.execute(
            "SELECT target_id, after_state FROM audit_log WHERE session_id=? AND action='session.record_usage' "
            "AND target_type='turn' AND target_id IN (?,?)", (parent, target, retry),
        ).fetchall()
        if not rows:
            return False
        if len(rows) != 1 or tuple(rows[0]) not in ((target, state), (retry, billing)):
            raise PersistenceError("Conflicting response accounting evidence.")
        return True

    def write(self, db: sqlite3.Connection, parent: str, *, recovery: bool = False) -> None:
        target, state = self._marker(recovery)
        ctx = current_trace()
        saved = db.execute(
            "INSERT INTO audit_log (timestamp_utc, correlation_id, session_id, worker_id, actor, "
            "action, target_type, target_id, after_state) VALUES (?,?,?,?,?,'session.record_usage','turn',?,?)",
            (now_iso(), ctx.correlation_id, parent, ctx.worker_id, ctx.actor, target, state),
        )
        if saved.rowcount != 1 or not db.execute(
            "SELECT 1 FROM audit_log WHERE id=? AND session_id=? AND action='session.record_usage' "
            "AND target_type='turn' AND target_id=? AND after_state=?",
            (saved.lastrowid, parent, target, state),
        ).fetchone():
            raise PersistenceError("Could not confirm response accounting.")
