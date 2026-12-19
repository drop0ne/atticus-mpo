"""A session reset forgives a charge, never the identity of its Worker run."""
from __future__ import annotations

import gc
import weakref
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core.errors import PersistenceError
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun
from tests.test_r4_accounting import induce_pending
from tests.test_r5_ownership import identity
from tests.test_worker_measurements import drain
from tests.test_worker_read_recovery import (
    PAID,
    assert_billed_once,
    assert_blocked,
    failed_poll,
    measurement,
    reject_replacement,
)

FAULTS = ("read", "after-owner", "interrupt", "writer", "insert", "durable")


def unpaid_worker(store, peer, sid, fault):
    """Poll one paid Worker to terminal failure. Only the last fault permits a pending row."""
    assert fault in FAULTS
    if fault == "durable":
        store._db.execute("""CREATE TEMP TRIGGER reject_bill BEFORE INSERT ON audit_log
                             WHEN NEW.action='worker.record_usage' BEGIN SELECT RAISE(IGNORE); END""")
    try:
        owner = failed_poll(store, peer, sid, fault)
    finally:
        if fault == "durable":
            store._db.execute("DROP TRIGGER reject_bill")
    assert peer.has_unpriced_worker_turns(sid)
    assert not peer.audit.query(action="worker.record_usage", session_id=sid)
    pending = peer.audit.query(action="worker.pending_usage", session_id=sid)
    assert len(pending) == int(fault == "durable")
    return owner


@pytest.fixture
def completion():
    with patch("providers.openai_provider.OpenAI") as sdk:
        call = sdk.return_value.chat.completions.create
        call.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="private response"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=20_000, completion_tokens=0),
        )
        yield call


def assert_retired(db, peer, a, b, replacement, completion):
    reject_replacement(db, replacement)
    with pytest.raises(PersistenceError):
        peer.bind_worker_execution(replacement)
    for store in (db, peer):
        store.retry_worker_usage(a)
    for sid in (a, b):
        assert not db.has_unpriced_worker_turns(sid)
        assert db.get_session(sid).total_cost_usd == 0
        assert not db.load_turns(sid)
    for action in ("worker.record_usage", "worker.export", "worker.merge"):
        assert not db.audit.query(action=action)
    completion.assert_called_once()


@pytest.mark.parametrize("fault", FAULTS)
@pytest.mark.parametrize("target", ["original", "other", "retained"])
def test_reset_retires_execution_across_stores(tmp_path, completion, fault, target):
    path = tmp_path / "reset.db"
    with SqliteStore(path) as first, SqliteStore(path) as second:
        a, b = first.new_session("same"), first.new_session("same")
        owner = unpaid_worker(first, second, a, fault)
        assert_blocked(second, a)
        second.clear_session_turns(a)
        assert not first.has_unpriced_worker_turns(a)
        replacement = replace(owner, parent_id=a if target == "original" else b,
                              chunk_id="different", objective="another objective")
        if target == "retained":
            assert_retired(first, second, a, b, replacement, completion)
            return
        refs = weakref.ref(first), weakref.ref(second), weakref.ref(owner)
    del first, second, owner
    gc.collect()
    assert all(ref() is None for ref in refs)
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        assert_retired(db, peer, a, b, replacement, completion)


@pytest.mark.parametrize("fault", FAULTS)
def test_replacement_without_reset_settles_once(tmp_path, completion, fault):
    path = tmp_path / "unresolved.db"
    with SqliteStore(path) as first, SqliteStore(path) as second:
        a, b = first.new_session("same"), first.new_session("same")
        owner = unpaid_worker(first, second, a, fault)
    del first, second
    gc.collect()
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        assert_blocked(db, a)
        reject_replacement(peer, replace(owner, parent_id=b))
        peer.retry_worker_usage(a)
        db.retry_worker_usage(a)
        assert_billed_once(db, owner, b)
        completion.assert_called_once()


@pytest.mark.parametrize("condition", ["NEW.action LIKE 'worker.%'", "NEW.action='session.clear_turns'"])
@pytest.mark.parametrize("failure", ["IGNORE", "ABORT,'denied'"])
def test_failed_reset_keeps_guard_and_history(tmp_path, completion, condition, failure):
    path = tmp_path / "failed.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        service = ConversationService(db)
        try:
            a, b = service.new_session("same"), db.new_session("same")
            original = service.add_user_turn("keep this")
            owner = unpaid_worker(peer, db, a, "read")
            db._db.execute(f"""CREATE TEMP TRIGGER deny BEFORE INSERT ON audit_log
                               WHEN {condition} BEGIN SELECT RAISE({failure}); END""")
            with pytest.raises(PersistenceError):
                service.clear_transcript()
            db._db.execute("DROP TRIGGER deny")
            assert service.get_transcript() == peer.load_turns(a) == [original]
            assert not peer.audit.query(action="session.clear_turns")
            assert_blocked(peer, a)
            peer.retry_worker_usage(a)
            db.retry_worker_usage(a)
            bill, = db.audit.query(action="worker.record_usage")
            assert bill["session_id"] == a and bill["correlation_id"] == owner.run_id
            assert db.get_session(a).total_cost_usd == .10
            assert db.get_session(b).total_cost_usd == 0
            completion.assert_called_once()
        finally:
            service.close()


def test_retirement_is_local_and_allows_a_new_execution(tmp_path, completion):
    path = tmp_path / "local.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        a = db.new_session("same")
        owner = unpaid_worker(db, peer, a, "insert")
        peer.clear_session_turns(a)
        records = db.audit.query(correlation_id=owner.run_id)
        assert all(owner.objective not in str(r) and "private response" not in str(r) for r in records)
        assert not db.audit.query(action="worker.pending_usage")
        completion.assert_called_once()

    with SqliteStore(tmp_path / "separate.db") as other:
        sid = other.new_session("same")
        local = replace(owner, parent_id=sid)
        other.bind_worker_execution(local)
        assert other.record_worker_usage(sid, measurement(local), owner=local)
        assert other.get_session(sid).total_cost_usd == .10

    with SqliteStore(path) as reopened:
        service = ConversationService(reopened)
        try:
            plan = plan_worker(PAID, reopened.get_session(a), (), "new", turn_limit=1)
            run = WorkerRun(plan, plan.build_worker(), service, reopened)
            run.worker.start()
            drain(run)
            assert run.snapshot().can_export and completion.call_count == 2
            bill, = reopened.audit.query(action="worker.record_usage")
            assert bill["correlation_id"] != owner.run_id
            assert reopened.get_session(a).total_cost_usd == .10
        finally:
            service.close()


def test_delete_then_clear_preserves_desktop_sequence(tmp_path):
    with SqliteStore(tmp_path / "deleted.db") as db:
        service = ConversationService(db)
        try:
            sid = service.new_session("current")
            service.add_user_turn("clear me")
            db.delete_session(sid)
            service.clear_transcript()
            assert not service.get_transcript()
            assert db.get_session(sid) is None
        finally:
            service.close()


def test_stale_cursor_cannot_bind_retired_identity(tmp_path):
    path = tmp_path / "cursor.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        a, b = db.new_session("same"), db.new_session("same")
        cursor = db._db.execute("SELECT id FROM sessions")
        try:
            # A direct pending entry has no live Worker binding to mask the stale read.
            induce_pending(peer, a)
            peer.clear_session_turns(a)
            assert not db.audit.query(action="worker.pending_usage")
            with pytest.raises(PersistenceError):
                db.bind_worker_execution(identity(b))
            assert {row["id"] for row in cursor} == {a, b}
        finally:
            cursor.close()
