"""Schema-9 Worker receipt checks. The caller owns the SQLite write transaction."""
from __future__ import annotations

import json
import sqlite3

from core.errors import PersistenceError
from core.types import Role, Speaker, Turn
from core.worker_delivery import WorkerDelivery, text_hash


def _state(raw: str) -> dict[str, object]:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise PersistenceError("Unreadable Worker receipt.") from exc
    if not isinstance(value, dict):
        raise PersistenceError("Invalid Worker receipt.")
    return value


def usage_rows(db: sqlite3.Connection, parent: str, run: str) -> list[dict[str, object]]:
    if not db.execute("SELECT 1 FROM sessions WHERE id=?", (parent,)).fetchone():
        raise PersistenceError("The worker's original parent session was removed.")
    rows = db.execute(
        "SELECT session_id, worker_id, target_id, after_state FROM audit_log "
        "WHERE correlation_id=? AND action='worker.record_usage' ORDER BY id", (run,),
    )
    result = []
    for n, row in enumerate(rows, 1):
        if row["session_id"] != parent:
            raise PersistenceError("The worker run belongs to a different parent session.")
        if row["worker_id"] != run or row["target_id"] != str(n):
            raise PersistenceError("Conflicting Worker usage sequence.")
        result.append(_state(row["after_state"]))
    return result


def write_receipt(
    db: sqlite3.Connection, timestamp: str, parent: str, run: str, action: str, target: str,
    state: dict[str, object],
) -> None:
    data = json.dumps(state)
    cursor = db.execute(
        "INSERT INTO audit_log (timestamp_utc, correlation_id, session_id, worker_id, actor, "
        "action, target_type, target_id, after_state) VALUES (?,?,?,?,?,?,?,?,?)",
        (timestamp, run, parent, run, "worker", action, "turn", target, data),
    )
    if cursor.rowcount != 1 or not db.execute(
        "SELECT 1 FROM audit_log WHERE id=? AND correlation_id=? AND session_id=? AND worker_id=? "
        "AND action=? AND target_id=? AND after_state=?",
        (cursor.lastrowid, run, parent, run, action, target, data),
    ).fetchone():
        raise PersistenceError("Worker receipt was not saved.")


def verify_turn(db: sqlite3.Connection, row_id: object, parent: str, turn: Turn) -> None:
    if not db.execute(
        "SELECT 1 FROM turns WHERE id=? AND session_id=? AND visibility=? AND text=? "
        "AND speaker=? AND role=? AND token_count=0 AND cost_usd=0",
        (row_id, parent, turn.visibility, turn.text, Speaker.SYSTEM.value, Role.SYSTEM.value),
    ).fetchone():
        raise PersistenceError("Worker handoff did not match a durable turn.")


def check_delivery(
    db: sqlite3.Connection, parent: str, run: str, key: str, turn: Turn, delivery: WorkerDelivery | None,
) -> tuple[str, str, dict[str, object]] | None:
    """Return None only on exact replay with the corresponding turn still present."""
    rows = usage_rows(db, parent, run)
    if delivery is None or delivery.owner.parent_id != parent or delivery.owner.run_id != run:
        raise PersistenceError("Handoff requires the exact finalized Worker source.")
    target, expected = delivery.render()
    internal = delivery.internal
    if (turn.text != expected or turn.session_id != parent or turn.speaker != Speaker.SYSTEM
            or turn.role != Role.SYSTEM or turn.visibility != ("internal" if internal else "user")
            or (not internal and key != target)):
        raise PersistenceError("Conflicting Worker handoff identity or content.")
    delivery.verify(rows)
    action = "worker.merge" if internal else "worker.export"
    state: dict[str, object] = {"visibility": turn.visibility, "text_sha256": text_hash(turn.text),
                                "chunk_id": delivery.owner.chunk_id}
    if delivery.number is not None:
        state.update(target=target, number=delivery.number, source=usage_digest(rows[delivery.number - 1]))
    existing = db.execute(
        "SELECT session_id, worker_id, after_state FROM audit_log "
        "WHERE correlation_id=? AND action=? AND target_id=?", (run, action, target),
    ).fetchall()
    if not existing:
        return action, target, state
    previous = _state(existing[0]["after_state"])
    row_id = previous.pop("turn_id", None)
    if (len(existing) != 1 or existing[0]["session_id"] != parent or existing[0]["worker_id"] != run
            or previous != state or type(row_id) is not int):
        raise PersistenceError("Conflicting Worker receipt for the same operation.")
    verify_turn(db, row_id, parent, turn)
    return None


def usage_digest(row: dict[str, object]) -> str:
    return text_hash(json.dumps(row, sort_keys=True))


def _verified_source(
    db: sqlite3.Connection, parent: str, receipt: sqlite3.Row, state: dict[str, object],
) -> bool:
    number = state.get("number")
    if type(number) is not int or number < 1 or state.get("target") != receipt["target_id"]:
        return False
    try:
        rows = usage_rows(db, parent, receipt["correlation_id"])
    except PersistenceError:
        return False
    if number > len(rows):
        return False
    source = rows[number - 1]
    return (source.get("complete") is True and source.get("turn_number") == number
            and source.get("chunk_id") == state.get("chunk_id") and state.get("source") == usage_digest(source))


def worker_origins(db: sqlite3.Connection, parent: str, rows: list[sqlite3.Row]) -> dict[int, str]:
    """Only verified visible exports may cross the provider boundary after reopen."""
    if not rows:
        return {}
    origins: dict[int, str] = {}
    by_id = {r["id"]: r for r in rows}
    for receipt in db.execute(
        "SELECT action, correlation_id, worker_id, target_id, after_state FROM audit_log "
        "WHERE session_id=? AND action IN ('worker.merge','worker.export')", (parent,),
    ):
        try:
            state = _state(receipt["after_state"])
        except PersistenceError:
            # Unverified Worker labels remain local via the conservative history filter.
            continue
        index = state.get("turn_id")
        if type(index) is not int or index not in by_id:
            continue
        row = by_id[index]
        authorized = (
            index not in origins and receipt["action"] == "worker.export"
            and receipt["worker_id"] == receipt["correlation_id"]
            and state.get("visibility") == row["visibility"] == "user"
            and row["speaker"] == Speaker.SYSTEM and row["role"] == Role.SYSTEM
            and row["text"].startswith(f"Worker {receipt['worker_id']}\n\nTurn ")
            and state.get("text_sha256") == text_hash(row["text"])
            and _verified_source(db, parent, receipt, state)
        )
        origins[index] = text_hash(row["text"]) if authorized else "private"
    return origins


def unresolved(db: sqlite3.Connection, parent: str) -> list[sqlite3.Row]:
    """A failed accounting attempt is evidence of risk, never evidence of payment or output."""
    return db.execute(
        "SELECT p.correlation_id, p.target_id, p.after_state FROM audit_log p "
        "WHERE p.session_id=? AND p.action='worker.pending_usage' "
        "AND p.id>COALESCE((SELECT MAX(id) FROM audit_log WHERE action='session.clear_turns' AND target_id=?),0) "
        "AND NOT EXISTS (SELECT 1 FROM audit_log r WHERE r.session_id=p.session_id "
        "AND r.correlation_id=p.correlation_id AND r.target_id=p.target_id AND r.action='worker.record_usage')",
        (parent, parent),
    ).fetchall()
