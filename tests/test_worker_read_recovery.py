"""Uncertain SQLite ownership reads must not discard usage or grant a delivery."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core.errors import PersistenceError
from persistence.sqlite_store import SqliteStore, TurnUsageReceipt
from services.conversation_service import ConversationService
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun
from tests.test_r4_accounting import MEASURED, induce_pending
from tests.test_r5_ownership import identity, transfer
from tests.test_worker_measurements import CLOUD, drain

PAID = replace(CLOUD, max_spend_usd=1.0)


@contextmanager
def poll_fault(db, peer, fault):
    """Limit the fault to polling on the SQLite owner's connection."""
    conn = db._db
    armed = fault != "after-owner"
    denied = []

    def trace(sql):
        nonlocal armed
        if "worker.record_usage" in sql and "FROM audit_log" in sql:
            armed = True

    def authorize(action, table, *_):
        if armed and ((fault in ("read", "after-owner") and action == sqlite3.SQLITE_READ)
                      or (fault == "insert" and action == sqlite3.SQLITE_INSERT and table == "audit_log")):
            denied.append(action)
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    if fault == "writer":
        conn.execute("PRAGMA busy_timeout=25")
        peer._db.execute("BEGIN EXCLUSIVE")
    elif fault == "interrupt":
        conn.set_progress_handler(lambda: 1, 1)
    else:
        conn.set_authorizer(authorize)
        conn.set_trace_callback(trace)
    try:
        yield
    finally:
        conn.set_progress_handler(None, 0)
        conn.set_authorizer(None)
        conn.set_trace_callback(None)
        if fault == "writer":
            peer._db.rollback()
    if fault in ("read", "after-owner", "insert"):
        assert denied


@pytest.fixture
def paid_mock():
    with patch("providers.openai_provider.OpenAI") as sdk:
        cloud = sdk.return_value.chat.completions.create
        cloud.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="original"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=20_000, completion_tokens=0),
        )
        yield cloud
        assert cloud.call_count <= 1


def failed_poll(db, peer, sid, fault):
    svc = ConversationService(db)
    try:
        plan = plan_worker(PAID, db.get_session(sid), (), "original", turn_limit=1)
        run = WorkerRun(plan, plan.build_worker(), svc, db)
        run.worker.start()
        with poll_fault(db, peer, fault):
            drain(run)
        snap = run.snapshot()
        assert snap.terminal and not snap.can_export and not snap.can_retry
        response, = snap.responses
        assert not response.usage_saved
        assert (response.input_tokens, response.output_tokens, response.cost_usd) == (20_000, 0, .10)
        return plan.bind(run.worker)
    finally:
        svc.close()


def assert_blocked(db, sid, cap=.05):
    assert db.has_unpriced_worker_turns(sid)
    assert db.has_unpriced_auto_turns(sid)
    svc = ConversationService(db)
    try:
        plan = plan_worker(replace(PAID, max_spend_usd=cap), db.get_session(sid), (), "fresh")
        with pytest.raises(ValueError, match="spend"):
            WorkerRun(plan, plan.build_worker(), svc, db)
    finally:
        svc.close()


def measurement(owner):
    return TurnUsageReceipt(owner.run_id, 1, owner.provider, owner.model_id, 20_000, 0, .10, False)


def reject_replacement(db, owner):
    with pytest.raises(PersistenceError):
        db.record_worker_usage(owner.parent_id, replace(measurement(owner), complete=True),
                               owner=owner, source="replacement")
    with pytest.raises(PersistenceError):
        transfer(db, owner)


def assert_billed_once(db, owner, other):
    a = owner.parent_id
    bill, = db.audit.query(action="worker.record_usage")
    assert bill["session_id"] == a and bill["correlation_id"] == owner.run_id
    state = json.loads(bill["after_state"])
    assert state["complete"] is False and state["source_sha256"] is None
    assert all(state[k] == v for k, v in owner.commitment(None).items())
    info = db.get_session(a)
    assert (info.total_input_tokens, info.total_output_tokens, info.total_cost_usd) == (20_000, 0, .10)
    assert not db.has_unpriced_worker_turns(a)
    assert db.get_session(other).total_cost_usd == 0
    assert not db.load_turns(a) and not db.load_turns(other)
    assert not db.audit.query(action="worker.export") and not db.audit.query(action="worker.merge")


@pytest.mark.parametrize("fault", ["read", "after-owner", "interrupt", "writer", "insert"])
def test_poll_failure_preserves_original_bill(tmp_path, fault, paid_mock):
    path = tmp_path / "worker.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        a, b = db.new_session("same"), db.new_session("same")
        owner = failed_poll(db, peer, a, fault)
        for store in (db, peer):
            assert_blocked(store, a)
        assert db.get_session(a).total_cost_usd == 0
        peer.retry_worker_usage(a)
        db.retry_worker_usage(a)
        assert_billed_once(db, owner, b)
    with SqliteStore(path) as reopened:
        reopened.retry_worker_usage(a)
        assert_billed_once(reopened, owner, b)
        paid_mock.assert_called_once()


@pytest.mark.parametrize("fault", ["read", "after-owner", "interrupt"])
def test_unresolved_execution_cannot_be_claimed_by_peer(tmp_path, fault, paid_mock):
    path = tmp_path / "conflict.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        a, b = db.new_session("same"), db.new_session("same")
        owner = failed_poll(db, peer, a, fault)
        for store in (peer, db):
            reject_replacement(store, replace(owner, parent_id=b, chunk_id="different", objective="other"))
            reject_replacement(store, replace(owner, chunk_id="different", objective="other"))
            with pytest.raises(PersistenceError):
                transfer(store, owner)
            store.retry_worker_usage(a)
        assert_billed_once(db, owner, b)
        paid_mock.assert_called_once()


@pytest.mark.parametrize("complete", [False, True])
def test_matching_read_failure_after_post_does_not_charge_again(tmp_path, complete):
    path = tmp_path / "matching.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        a = db.new_session("a")
        owner = identity(a)
        charge = replace(measurement(owner), complete=complete)
        source = "original" if complete else None
        assert db.record_worker_usage(a, charge, owner=owner, source=source)
        original, = db.audit.query(action="worker.record_usage")
        with poll_fault(db, peer, "read"), pytest.raises(PersistenceError):
            db.record_worker_usage(a, charge, owner=owner, source=source)
        peer.retry_worker_usage(a)
        db.retry_worker_usage(a)
        assert not peer.has_unpriced_worker_turns(a)
        assert db.audit.query(action="worker.record_usage") == [original]
        assert db.get_session(a).total_cost_usd == .10
        assert not db.load_turns(a)
        with pytest.raises(PersistenceError):
            transfer(peer, owner)


@pytest.mark.parametrize("previous", ["posted", "pending"])
def test_unreadable_incompatible_claim_cannot_mask_durable_owner(tmp_path, previous):
    path = tmp_path / "prior.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        a, b = db.new_session("same"), db.new_session("same")
        if previous == "pending":
            induce_pending(db, a)
        else:
            assert db.record_worker_usage(a, MEASURED, owner=identity(a))
        other = identity(b, "different", "other")
        with poll_fault(db, peer, "read"), pytest.raises(PersistenceError):
            db.record_worker_usage(b, replace(MEASURED, complete=True), owner=other, source="replacement")
        peer.retry_worker_usage(a)
        db.retry_worker_usage(a)
        reject_replacement(peer, other)
        assert not db.has_unpriced_worker_turns(a)
        assert db.get_session(a).total_cost_usd == .10
        assert db.get_session(b).total_cost_usd == 0
        bill, = db.audit.query(action="worker.record_usage")
        assert bill["session_id"] == a
        assert not db.load_turns(a) and not db.load_turns(b)


def test_unresolved_measurement_survives_last_store_replacement(tmp_path, paid_mock):
    import gc

    path = tmp_path / "reopen.db"
    with SqliteStore(path) as primary, SqliteStore(path) as peer:
        a, b = primary.new_session("A"), primary.new_session("B")
        owner = failed_poll(primary, peer, a, "interrupt")
    del primary, peer
    gc.collect()
    with SqliteStore(path) as reopened:
        assert_blocked(reopened, a)
        reject_replacement(reopened, replace(owner, parent_id=b))
        reopened.retry_worker_usage(a)
        reopened.retry_worker_usage(a)
        assert_billed_once(reopened, owner, b)
        paid_mock.assert_called_once()


def test_an_earlier_direct_claim_cannot_supersede_a_bound_execution(tmp_path, paid_mock):
    path = tmp_path / "reserved.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        a, b = db.new_session("A"), db.new_session("B")
        service = ConversationService(db)
        try:
            plan = plan_worker(PAID, db.get_session(a), (), "original", turn_limit=1)
            run = WorkerRun(plan, plan.build_worker(), service, db)
            owner = run._identity
            other = replace(owner, parent_id=b)
            with poll_fault(peer, db, "interrupt"), pytest.raises(PersistenceError):
                peer.record_worker_usage(b, measurement(other), owner=other)
            reject_replacement(peer, other)
            run.worker.start()
            with poll_fault(db, peer, "read"):
                drain(run)
            assert_blocked(peer, a)
            peer.retry_worker_usage(b)
            db.retry_worker_usage(a)
            peer.retry_worker_usage(a)
            assert_billed_once(peer, owner, b)
            paid_mock.assert_called_once()
        finally:
            service.close()


@pytest.mark.parametrize("source", ["original", "different"])
def test_read_loss_reconciles_only_the_matching_finalized_receipt(tmp_path, source):
    path = tmp_path / "confirmed.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        a = db.new_session("original")
        svc = ConversationService(db)
        try:
            plan = plan_worker(PAID, db.get_session(a), (), "original", turn_limit=1)
            run = WorkerRun(plan, plan.build_worker(), svc, db)
            owner = run._identity
            charge = replace(measurement(owner), complete=True)
            assert peer.record_worker_usage(a, charge, owner=owner, source="original")
            original, = db.audit.query(action="worker.record_usage")
            with poll_fault(db, peer, "read"), pytest.raises(PersistenceError):
                db.record_worker_usage(a, charge, owner=owner, source=source)
            assert_blocked(peer, a, cap=1.0)
            for store in (peer, db):
                if source == "original":
                    store.retry_worker_usage(a)
                else:
                    with pytest.raises(PersistenceError):
                        store.retry_worker_usage(a)
            assert peer.has_unpriced_worker_turns(a) is (source != "original")
            assert db.audit.query(action="worker.record_usage") == [original]
            assert db.get_session(a).total_cost_usd == .10
            assert not db.load_turns(a)
        finally:
            svc.close()


@pytest.mark.parametrize("prior", ["pending", "posted"])
def test_execution_cannot_reserve_an_existing_durable_run(tmp_path, prior):
    path = tmp_path / "duplicate.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        a, b = db.new_session("A"), db.new_session("B")
        if prior == "pending":
            induce_pending(db, a)
        else:
            db.record_worker_usage(a, MEASURED, owner=identity(a))
        svc = ConversationService(peer)
        try:
            plan = plan_worker(PAID, peer.get_session(b), (), "other", turn_limit=1)
            worker = plan.build_worker()
            worker._session_id = MEASURED.run_id
            with pytest.raises(PersistenceError):
                WorkerRun(plan, worker, svc, peer)
            peer.retry_worker_usage(a)
            db.retry_worker_usage(a)
            assert db.get_session(a).total_cost_usd == .10
            assert not db.has_unpriced_worker_turns(a)
            assert db.get_session(b).total_cost_usd == 0
        finally:
            svc.close()
