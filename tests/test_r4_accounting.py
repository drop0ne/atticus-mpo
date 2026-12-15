"""Worker measurement limits, retained failures and strict recovery on disposable stores."""
from __future__ import annotations

import json
import time
from dataclasses import replace
from unittest.mock import patch

import pytest

from core.errors import PersistenceError
from core.types import ProgramSettings, ProviderName
from core.worker_delivery import WorkerIdentity
from persistence.sqlite_store import SqliteStore, TurnUsageReceipt
from services.conversation_service import ConversationService
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun

LIMIT = (1 << 63) - 1
CLOUD = ProviderName.OPENAI
MEASURED = TurnUsageReceipt("fixture", 1, "openai", "gpt-4o", 5, 3, 0.10, False)
PENDING = "SELECT after_state FROM audit_log WHERE action='worker.pending_usage'"


def induce_pending(db, sid):
    db._db.execute("""CREATE TEMP TRIGGER reject BEFORE INSERT ON audit_log
                      WHEN NEW.action='worker.record_usage' BEGIN SELECT RAISE(IGNORE); END""")
    with pytest.raises(PersistenceError):
        db.record_worker_usage(sid, MEASURED, owner=WorkerIdentity(
            sid, "fixture", "chunk", CLOUD.value, "gpt-4o", "synthetic"))
    db._db.execute("DROP TRIGGER reject")
    return db._db.execute(PENDING).fetchone()[0]


def corrupt(raw, fault):
    state = json.loads(raw)
    if fault == "missing":
        del state["cost_usd"]
    elif fault == "duplicate":
        return '{"cost_usd":-0.25,' + raw[1:]
    elif fault == "malformed":
        return "{"
    elif fault == "array":
        return "[]"
    else:
        state.update(fault)
    return json.dumps(state)


@pytest.mark.parametrize("fault", [
    {"cost_usd": -0.25}, {"cost_usd": "0.1"}, {"cost_usd": True}, {"cost_usd": float("inf")},
    {"cost_usd": float("nan")}, {"input_tokens": -1}, {"output_tokens": -1}, {"input_tokens": True},
    {"input_tokens": LIMIT + 1}, {"output_tokens": 1.5}, {"turn_number": True}, {"complete": True},
    {"source_sha256": "tampered"}, {"provider": "missing"}, {"model_id": ""},
    "missing", "malformed", "array", "duplicate",
])
def test_corrupt_pending_never_debits_or_clears_guard(tmp_path, fault):
    path = tmp_path / "recovery.db"
    with SqliteStore(path) as db:
        sid = db.new_session("fixture")
        assert db.record_worker_usage(sid, replace(MEASURED, run_id="prior", cost_usd=.50))
        raw = corrupt(induce_pending(db, sid), fault)
        with db._db:
            db._db.execute("UPDATE audit_log SET after_state=? WHERE action='worker.pending_usage'", (raw,))
    with SqliteStore(path) as db:
        for _ in range(2):
            assert db.has_unpriced_worker_turns(sid)
            with pytest.raises(PersistenceError):
                db.retry_worker_usage(sid)
            assert db._db.execute(PENDING).fetchone()[0] == raw
            assert db.has_unpriced_auto_turns(sid)
            assert db.get_session(sid).total_cost_usd == .50
            assert db.get_session(sid).total_input_tokens == 5
            assert not db.load_turns(sid)
            assert len(db.audit.query(action="worker.record_usage")) == 1


@pytest.mark.parametrize("unknown", [False, True])
def test_recovery_is_idempotent_and_never_authorizes_delivery(tmp_path, unknown):
    path = tmp_path / "positive.db"
    with SqliteStore(path) as db:
        sid = db.new_session("fixture")
        db.record_worker_usage(sid, replace(MEASURED, run_id="prior", cost_usd=.5))
        raw = induce_pending(db, sid)
        if unknown:
            with db._db:
                db._db.execute("UPDATE audit_log SET after_state=? WHERE action='worker.pending_usage'",
                               (corrupt(raw, {"cost_usd": None, "output_tokens": None}),))
    with SqliteStore(path) as db:
        db.retry_worker_usage(sid)
        db.retry_worker_usage(sid)
        svc = ConversationService(db)
        assert db.get_session(sid).total_cost_usd == (.50 if unknown else .60)
        assert db.get_session(sid).total_input_tokens == 10
        assert db.has_unpriced_worker_turns(sid) is unknown
        assert len(db.audit.query(action="worker.record_usage")) == 2
        with pytest.raises(PersistenceError):
            svc.handoff_worker_output(sid, run_id="fixture", handoff_id="response-1", text="invalid", internal=False)
        assert not db.load_turns(sid)
        svc.close()


@pytest.mark.parametrize("field,value", [
    ("input_tokens", -1), ("output_tokens", LIMIT + 1), ("input_tokens", 2.0),
    ("input_tokens", True), ("cost_usd", "0.25"), ("cost_usd", float("nan")),
    ("cost_usd", -1), ("cost_usd", float("inf")), ("cost_usd", True),
    ("cost_usd", 10**400), ("complete", 1), ("turn_number", True),
])
def test_untrusted_direct_receipt_rejected_before_writes(tmp_path, field, value):
    with SqliteStore(tmp_path / "direct.db") as db:
        sid = db.new_session("fixture")
        with pytest.raises(PersistenceError):
            db.record_worker_usage(sid, replace(MEASURED, **{field: value}))
        assert not db.audit.query(action="worker.record_usage")
        assert db.get_session(sid).total_input_tokens == 0


@pytest.mark.parametrize(("field","value"), [
    ("total_tokens", LIMIT), ("total_input_tokens", LIMIT), ("total_output_tokens", LIMIT),
    ("total_cost_usd", 1e308),
])
def test_cumulative_overflow_remains_pending_without_sqlite_real_promotion(tmp_path, field, value):
    with SqliteStore(tmp_path / "totals.db") as db:
        sid = db.new_session("fixture")
        with db._db:
            db._db.execute(f"UPDATE sessions SET {field}=? WHERE id=?", (value, sid))
        charge = replace(MEASURED, cost_usd=1e308) if field == "total_cost_usd" else MEASURED
        with pytest.raises(PersistenceError):
            db.record_worker_usage(sid, charge, owner=WorkerIdentity(
                sid, "fixture", "chunk", CLOUD.value, "gpt-4o", "synthetic"))
        with pytest.raises(PersistenceError):
            db.retry_worker_usage(sid)
        row = db._db.execute(f"SELECT {field} FROM sessions WHERE id=?", (sid,)).fetchone()
        assert row[0] == value and type(row[0]) is type(value)
        assert db.has_unpriced_worker_turns(sid) and not db.audit.query(action="worker.record_usage")
        assert json.loads(db._db.execute(PENDING).fetchone()[0])["input_tokens"] == 5


@pytest.mark.parametrize("bad", [LIMIT + 1, -1, True, 1.25, "7", float("inf")])
@pytest.mark.parametrize("side", ["input", "output"])
def test_invalid_measurement_does_not_lose_other_side_or_escape_owner(tmp_path, side, bad):
    cfg = ProgramSettings(enabled_providers=("ollama",), starter_provider=ProviderName.OLLAMA,
                          ollama_model="synthetic", stream=False, max_bridge_turns=1)
    with SqliteStore(tmp_path / "count.db") as db, patch("providers.ollama_provider.httpx.post") as post:
        svc = ConversationService(db)
        sid = svc.new_session("fixture")
        post.return_value.json.return_value = {
            "done": True, "done_reason": "stop", "message": {"content": "finished"},
            "prompt_eval_count": bad if side == "input" else 5, "eval_count": bad if side == "output" else 3,
        }
        plan = plan_worker(cfg, db.get_session(sid), (), "fixture")
        run = WorkerRun(plan, plan.build_worker(), svc, db)
        run.worker.start()
        deadline = time.monotonic() + 5
        while not run.snapshot().terminal and time.monotonic() < deadline:
            run.poll()
            time.sleep(.002)
        assert run.snapshot().terminal and post.call_count == 1
        receipts = db.audit.query(action="worker.record_usage", session_id=sid)
        assert len(receipts) == 1
        charge = json.loads(receipts[0]["after_state"])
        expected = (None, 3) if side == "input" else (5, None)
        assert (charge["input_tokens"], charge["output_tokens"]) == expected
        info = db.get_session(sid)
        assert (info.total_input_tokens, info.total_output_tokens) == tuple(v or 0 for v in expected)
        svc.close()


@pytest.mark.parametrize("override", [False, True])
def test_direct_retry_cannot_replace_pending_evidence_or_enable_delivery(tmp_path, override):
    with SqliteStore(tmp_path / "retry.db") as db:
        sid = db.new_session("fixture")
        raw = induce_pending(db, sid)
        owner = WorkerIdentity(sid, "fixture", "chunk", CLOUD.value, "gpt-4o", "synthetic")
        if override:
            with pytest.raises(PersistenceError):
                db.record_worker_usage(sid, replace(MEASURED, cost_usd=.01), owner=owner)
            assert db.has_unpriced_worker_turns(sid)
            assert db.get_session(sid).total_cost_usd == 0
        else:
            assert db.record_worker_usage(sid, replace(MEASURED, complete=True), owner=owner, source="replacement")
            db.retry_worker_usage(sid)
            recorded = db.audit.query(action="worker.record_usage")
            assert len(recorded) == 1 and json.loads(recorded[0]["after_state"]) == json.loads(raw)
            assert db.get_session(sid).total_cost_usd == .10
        assert db._db.execute(PENDING).fetchone()[0] == raw


@pytest.mark.parametrize("damaged", ["damaged", -0.01])
def test_recovery_cannot_coerce_damaged_prior_balance(tmp_path, damaged):
    from services.bridge_run import validate_session_budget

    with SqliteStore(tmp_path / "damaged.db") as db:
        sid = db.new_session("fixture")
        raw = induce_pending(db, sid)
        with db._db:
            db._db.execute("UPDATE sessions SET total_cost_usd=? WHERE id=?", (damaged, sid))
        with pytest.raises(ValueError):
            validate_session_budget(db.get_session(sid), 1.0, True)
        with pytest.raises(PersistenceError):
            db.retry_worker_usage(sid)
        assert db.has_unpriced_worker_turns(sid)
        assert db.get_session(sid).total_cost_usd == damaged
        assert db._db.execute(PENDING).fetchone()[0] == raw
        assert not db.audit.query(action="worker.record_usage")


def test_contradictory_pending_history_preserved_and_guarded(tmp_path):
    with SqliteStore(tmp_path / "contradiction.db") as db:
        sid = db.new_session("fixture")
        raw = induce_pending(db, sid)
        db.retry_worker_usage(sid)
        assert not db.has_unpriced_worker_turns(sid)
        altered = corrupt(raw, {"cost_usd": .30})
        with db._db:
            db._db.execute("UPDATE audit_log SET after_state=? WHERE action='worker.pending_usage'", (altered,))
        db.retry_worker_usage(sid)
        assert db.has_unpriced_worker_turns(sid)
        assert db._db.execute(PENDING).fetchone()[0] == altered
        assert db.get_session(sid).total_cost_usd == .10
