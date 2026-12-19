"""Schema-9 Worker receipt checks. The caller owns the SQLite write transaction."""
from __future__ import annotations

import json
import sqlite3
import threading
from fractions import Fraction
from pathlib import Path
from weakref import WeakValueDictionary

from core.errors import PersistenceError
from core.measurements import measured_tokens, valid_cost
from core.trace_context import current_trace
from core.types import ProviderName, Role, Speaker, Turn
from core.worker_delivery import WorkerDelivery, WorkerIdentity, text_hash
from persistence.response_usage import ResponseCharge


class PendingCharges:
    """Keep billing evidence per local file, without retaining jobs or their text."""

    def __init__(self, *, file_backed: bool = True) -> None:
        self._file_backed = file_backed
        self.entries: dict[tuple[str, str, str], dict[str, object]] = {}
        self.responses: dict[str, dict[str, ResponseCharge]] = {}
        self.executions: WeakValueDictionary[str, WorkerIdentity] = WeakValueDictionary()
        # Live dispatch ownership ends at terminal reconciliation. Source
        # bindings can live longer for an explicit handoff or billing retry.
        self.live: WeakValueDictionary[str, WorkerIdentity] = WeakValueDictionary()
        self.manual: set[str] = set()
        self.uncertain: dict[str, str] = {}
        self.epochs: dict[str, int] = {}
        self.attempts: dict[tuple[str, str, str], str] = {}
        self.lock = threading.RLock()
        self._retired: set[str] = set()

    def remember(self, key: tuple[str, str, str], state: dict[str, object]) -> None:
        # No source commitment can be delivered from this ledger. A digest
        # lets recovery recognize an exact previous commit with a lost reply.
        billing = dict(state, complete=False, source_sha256=None)
        if self.entries.setdefault(key, billing) != billing:
            raise PersistenceError("Conflicting unresolved Worker measurement.")
        self.attempts.setdefault(key, usage_digest(state))
        self._retain()

    def remember_response(self, parent: str, charge: ResponseCharge) -> None:
        self.responses.setdefault(parent, {}).setdefault(charge.key, charge)
        self._retain()

    def settled_response(self, parent: str, charge: ResponseCharge) -> None:
        del self.responses[parent][charge.key]
        if not self.responses[parent]:
            del self.responses[parent]
        self._release_if_empty()

    def _retain(self) -> None:
        if self._file_backed:
            with _ledger_lock:
                _unsettled.add(self)

    def settled(self, key: tuple[str, str, str]) -> None:
        self.entries.pop(key, None)
        self.attempts.pop(key, None)
        self._release_if_empty()

    def _release_if_empty(self) -> None:
        if self._file_backed and not self.entries and not self.responses:
            with _ledger_lock:
                _unsettled.discard(self)

    def clear(self, parent: str) -> None:
        # A history reset forgives an outstanding balance, never the source binding.
        with self.lock:
            self.epochs[parent] = self.epochs.get(parent, 0) + 1
            self.responses.pop(parent, None)
            self._release_if_empty()
            for key in tuple(self.entries):
                if key[0] == parent:
                    self._retired.add(key[1])
                    self.settled(key)

    def check_parent(self, parent: str, run: str) -> None:
        if run in self._retired:
            raise PersistenceError("Worker run predates the session reset.")
        if any(key[1] == run and key[0] != parent for key in self.entries):
            raise PersistenceError("The pending Worker run belongs to a different parent session.")


_ledgers: WeakValueDictionary[Path, PendingCharges] = WeakValueDictionary()
_ledger_lock = threading.Lock()
# An outstanding bill must survive replacement of the last store in this process.
_unsettled: set[PendingCharges] = set()


def pending_charges(path: Path) -> PendingCharges:
    if str(path) == ":memory:":
        return PendingCharges(file_backed=False)
    with _ledger_lock:
        return _ledgers.setdefault(path.resolve(), PendingCharges())


def write_reset(db: sqlite3.Connection, timestamp: str, parent: str, runs: set[str], attempt: str) -> None:
    """Commit only identities for memory-only runs, never their source or a new charge."""
    ctx = current_trace()
    markers: list[tuple[str | None, ...]] = [
        (timestamp, run, parent, run, ctx.actor, "worker.retire", "worker", run, None)
        for run in sorted(runs)
    ]
    markers.append((timestamp, ctx.correlation_id, ctx.session_id, ctx.worker_id, ctx.actor,
                    "session.clear_turns", "session", parent, attempt))
    # The reset boundary controls which receipts count. Unlike best-effort
    # telemetry it must be present in the very same transaction as the reset.
    start = db.execute("SELECT COALESCE(MAX(id), 0) FROM audit_log").fetchone()[0]
    columns = "timestamp_utc, correlation_id, session_id, worker_id, actor, action, target_type, target_id, detail"
    db.executemany(f"INSERT INTO audit_log ({columns}) VALUES (?,?,?,?,?,?,?,?,?)", markers)
    saved = db.execute(f"SELECT {columns} FROM audit_log WHERE id>? ORDER BY id", (start,))
    if [tuple(row) for row in saved] != markers:
        raise PersistenceError("Session reset or Worker retirement could not be confirmed.")


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise PersistenceError("Ambiguous Worker receipt.")
    return result


def _identifier(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _digest(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def validate_usage(state: dict[str, object]) -> None:
    """Validate without coercion. Null means unknown, a missing key is damaged evidence."""
    if (not _identifier(state.get("run_id")) or not _identifier(state.get("model_id"))
            or state.get("provider") not in tuple(p.value for p in ProviderName)
            or not measured_tokens(state.get("turn_number")) or type(state.get("complete")) is not bool):
        raise PersistenceError("Invalid Worker usage identity.")
    for key in ("input_tokens", "output_tokens"):
        if key not in state or (state[key] is not None and measured_tokens(state[key]) is None):
            raise PersistenceError("Invalid Worker token measurement.")
    if "cost_usd" not in state or (state["cost_usd"] is not None and not valid_cost(state["cost_usd"])):
        raise PersistenceError("Invalid Worker cost measurement.")
    # Billing-only records can predate the introduction of source commitments.
    bound = state.keys() & {"chunk_id", "objective_sha256", "source_sha256"}
    if bound and (not _identifier(state.get("chunk_id")) or not _digest(state.get("objective_sha256"))
                or "source_sha256" not in state
                or not (_digest(state["source_sha256"]) if state["complete"] else state["source_sha256"] is None)):
        raise PersistenceError("Invalid Worker usage commitment.")


def validate_totals(row: sqlite3.Row) -> None:
    # SQLite silently promotes overflowing integer sums to REAL.
    if (any(measured_tokens(row[k]) is None for k in ("total_tokens", "total_input_tokens", "total_output_tokens"))
            or not valid_cost(row["total_cost_usd"])):
        raise PersistenceError("Worker totals exceed the supported range.")


def _check_identity(state: dict[str, object], run: str, target: str) -> None:
    validate_usage(state)
    if state["run_id"] != run or str(state["turn_number"]) != target:
        raise PersistenceError("Conflicting Worker usage identity.")


def _state(raw: str) -> dict[str, object]:
    try:
        value = json.loads(raw, object_pairs_hook=_unique)
    except (TypeError, ValueError, RecursionError) as exc:
        raise PersistenceError("Unreadable Worker receipt.") from exc
    if not isinstance(value, dict):
        raise PersistenceError("Invalid Worker receipt.")
    return value


def usage_rows(db: sqlite3.Connection, parent: str, run: str) -> list[dict[str, object]]:
    if not db.execute("SELECT 1 FROM sessions WHERE id=?", (parent,)).fetchone():
        raise PersistenceError("The worker's original parent session was removed.")
    rows = db.execute(
        "SELECT action, session_id, worker_id, target_id, after_state, "
        "id <= COALESCE((SELECT MAX(id) FROM audit_log WHERE action='session.clear_turns' AND target_id=?),0) "
        "AS retired FROM audit_log WHERE correlation_id=? "
        "AND action IN ('worker.record_usage','worker.pending_usage','worker.retire') ORDER BY id", (parent, run),
    )
    result: list[dict[str, object]] = []
    for row in rows:
        # A reset starts a spending period, but never transfers a run identity.
        if row["session_id"] != parent:
            raise PersistenceError("The worker run belongs to a different parent session.")
        if row["retired"] or row["action"] == "worker.retire":
            raise PersistenceError("Worker run predates the session reset.")
        if row["action"] == "worker.pending_usage":
            continue  # A pending charge reserves ownership without authorizing delivery.
        n = len(result) + 1
        if row["worker_id"] != run or row["target_id"] != str(n):
            raise PersistenceError("Conflicting Worker usage sequence.")
        state = _state(row["after_state"])
        _check_identity(state, run, str(n))
        result.append(state)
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
        "SELECT p.correlation_id, p.worker_id, p.target_id, p.after_state FROM audit_log p "
        "WHERE p.session_id=? AND p.action='worker.pending_usage' "
        "AND p.id>COALESCE((SELECT MAX(id) FROM audit_log WHERE action='session.clear_turns' AND target_id=?),0) "
        "AND NOT EXISTS (SELECT 1 FROM audit_log r WHERE r.session_id=p.session_id "
        "AND r.correlation_id=p.correlation_id AND r.target_id=p.target_id AND r.action='worker.record_usage')",
        (parent, parent),
    ).fetchall()


def pending_states(
    db: sqlite3.Connection, parent: str, unsaved: dict[tuple[str, str, str], dict[str, object]],
    *, run: str | None = None,
) -> dict[tuple[str, str, str], dict[str, object]]:
    """Preflight the entire selected batch before posting any charge, including memory fallback."""
    pending: dict[tuple[str, str, str], dict[str, object]] = {}

    def add(key: tuple[str, str, str], state: dict[str, object]) -> None:
        _check_identity(state, key[1], key[2])
        if (state["complete"] is not False or state.get("source_sha256") is not None
                or pending.setdefault(key, state) != state):
            raise PersistenceError("Invalid or conflicting pending Worker charge.")

    for row in unresolved(db, parent):
        correlation = row["correlation_id"]
        if run is None or correlation == run:
            if row["worker_id"] != correlation:
                raise PersistenceError("Conflicting pending Worker identity.")
            add((parent, correlation, row["target_id"]), _state(row["after_state"]))
    for key, state in unsaved.items():
        if key[0] == parent and (run is None or key[1] == run):
            add(key, state)
    return pending


def _session_charge(
    row: sqlite3.Row, state: dict[str, object], auto: dict[str, str], markers: set[str],
) -> Fraction | None:
    """Verify one committed balance update without repricing or counting output."""
    marker = row["target_id"]
    if not isinstance(marker, str) or marker in markers or row["target_type"] != "turn":
        return None
    markers.add(marker)
    kind, _, target = marker.partition(":")
    if not target:
        return None
    if kind == "auto":
        # The balance update witnesses even the last Auto response. If
        # its receipt pair disappears there is no later turn to do so.
        if target not in auto or state != {"auto_target": target, "sha256": auto[target]}:
            return None
        return Fraction(0)  # Already counted via the Auto receipt.
    if kind == "recovery" and target in auto:
        return None
    # Count ordinary, speech and billing-only deltas so a later request cannot
    # hide an earlier deficit. Never infer charges from transcript duplicates.
    if (kind not in ("manual", "recovery", "speech") or set(state) != {"input_tokens", "output_tokens", "cost_usd"}
            or (kind == "speech" and state["output_tokens"] != 0)
            or not valid_cost(state["cost_usd"])):
        return None
    for count in (state["input_tokens"], state["output_tokens"]):
        # Local Auto can have known zero cost without reporting token counts.
        if count is None and kind == "recovery" and state["cost_usd"] == 0:
            continue
        if measured_tokens(count) is None:
            return None
    return Fraction(str(state["cost_usd"]))


def verified_history(
    db: sqlite3.Connection, parent: str, expected_auto: tuple[dict[str, object], ...],
) -> Fraction | None:
    """Read the session and current receipts together, including a session with no receipts.

    New Auto receipts have a separate commitment to the dispatched measurements.
    Check both directions, preserving legacy receipts without retroactive commitments.
    Other legitimate activity can increase the balance above the confirmed floor.
    """
    floor = Fraction(0)
    total: Fraction | None = None
    pending: dict[tuple[str, str], dict[str, object]] = {}
    posted: set[tuple[str, str]] = set()
    auto: dict[str, str] = {}
    usage_targets: set[str] = set()
    commitments: dict[tuple[str, str], dict[str, object]] = {}
    run = expected_auto[0]["run_id"] if expected_auto else None
    seen = 0
    # Auto turn identity is global. A duplicate under a different parent
    # would be invisible in the session's balance query below.
    if run is not None and db.execute(
        "SELECT COUNT(*) FROM audit_log WHERE correlation_id=? AND action='bridge_auto.record_turn'", (run,),
    ).fetchone()[0] != len(expected_auto):
        return None
    # A copied receipt on another parent must still fail after the active run ends.
    if db.execute(
        "SELECT 1 FROM audit_log c JOIN audit_log r ON r.correlation_id=c.correlation_id "
        "WHERE c.session_id=? AND c.action='bridge_auto.commitment' "
        "AND c.id>COALESCE((SELECT MAX(id) FROM audit_log WHERE action='session.clear_turns' AND target_id=?),0) "
        "AND r.action='bridge_auto.record_turn' AND r.session_id IS NOT c.session_id LIMIT 1",
        (parent, parent),
    ).fetchone():
        return None
    for row in db.execute(
        "SELECT a.id,a.detail,a.actor,a.action,a.correlation_id,a.worker_id,a.target_type,a.target_id,a.after_state,s.total_cost_usd "
        "FROM sessions s LEFT JOIN audit_log a ON a.session_id=s.id "
        "AND a.action IN ('worker.record_usage','worker.pending_usage','bridge_auto.record_turn',"
        "'bridge_auto.commitment','session.record_usage') "
        "AND a.id>COALESCE((SELECT MAX(id) FROM audit_log WHERE action='session.clear_turns' AND target_id=?),0) "
        "WHERE s.id=? ORDER BY a.id", (parent, parent),
    ):
        if total is None:
            if not valid_cost(row["total_cost_usd"]):
                return None
            total = Fraction(str(row["total_cost_usd"]))
        if row["action"] is None:  # LEFT JOIN, no charges in the current period.
            continue
        state = _state(row["after_state"])
        key = (row["correlation_id"], row["target_id"])
        if row["action"] == "bridge_auto.commitment":
            if (row["actor"] != "worker" or row["target_type"] != "turn" or row["worker_id"] != key[0]
                    or commitments.pop(key, None) != state):
                return None
            continue  # Verify only. Never add this record to the spending floor.
        if row["action"] == "session.record_usage":
            delta = _session_charge(row, state, auto, usage_targets)
            if delta is None:
                return None
            floor += delta
            continue
        cost = state.get("cost_usd")
        if not valid_cost(cost):
            return None
        if row["action"] != "worker.pending_usage":
            # Sum the recorded decimal amounts exactly, independent of the
            # caller's Decimal context and without rounding sub-cent charges.
            floor += Fraction(str(cost))
        if row["action"] == "bridge_auto.record_turn":
            validate_usage(state)
            target = f"{state['run_id']}:{state['turn_number']}"
            if (target in auto or "recovery:" + target in usage_targets
                    or row["target_id"] != target or row["worker_id"] != state["run_id"]
                    or row["correlation_id"] != state["run_id"]):
                return None
            auto[target] = usage_digest(state)
            if row["detail"] == "bridge_auto.commitment":
                # A surviving later turn also witnesses its predecessor, even
                # when both copies of the earlier accounting evidence are gone.
                number = state["turn_number"]
                if (row["actor"] != "worker" or row["target_type"] != "turn"
                        or not isinstance(number, int)
                        or (number != 1 and f"{key[0]}:{number - 1}" not in auto)):
                    return None
                commitments[key] = {"receipt_id": row["id"], "sha256": auto[target]}
            if state["run_id"] == run:
                if (row["actor"] != "worker" or row["target_type"] != "turn"
                        or seen >= len(expected_auto) or state != expected_auto[seen]):
                    return None
                seen += 1
            continue
        if row["worker_id"] != key[0] or key in posted:
            return None
        _check_identity(state, *key)
        if row["action"] == "worker.pending_usage":
            if state["complete"] or pending.setdefault(key, state) != state:
                return None
        else:
            if key in pending and pending.pop(key) != state:
                return None
            posted.add(key)
    if total is None or pending or commitments or seen != len(expected_auto):
        return None
    # Preserve the existing relative reconciliation tolerance (1e-12).
    # It never discounts either amount when enforcing a spending limit.
    if total < floor and (floor - total) * 10**12 > floor:
        return None
    return max(total, floor)
