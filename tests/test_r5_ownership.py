"""A run is bound at the first charge attempt, even before a durable posting."""
from __future__ import annotations

import json
from contextlib import nullcontext
from dataclasses import replace

import pytest

from core.errors import PersistenceError
from core.worker_delivery import WorkerDelivery, WorkerIdentity
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from tests.test_r4_accounting import MEASURED, PENDING, induce_pending


def identity(parent, chunk="chunk", objective="synthetic"):
    return WorkerIdentity(parent, MEASURED.run_id, chunk, MEASURED.provider, MEASURED.model_id, objective)


def memory_pending(db, sid):
    db._db.execute("""CREATE TEMP TRIGGER reject_all BEFORE INSERT ON audit_log
                      WHEN NEW.action LIKE 'worker.%' BEGIN SELECT RAISE(IGNORE); END""")
    with pytest.raises(PersistenceError):
        db.record_worker_usage(sid, MEASURED, owner=identity(sid))
    db._db.execute("DROP TRIGGER reject_all")
    assert not db._db.execute(PENDING).fetchone()
    assert db.has_unpriced_worker_turns(sid)


def transfer(db, owner):
    delivery = WorkerDelivery(owner, ("replacement",), 1)
    key, text = delivery.render()
    service = ConversationService(db)
    try:
        return service.handoff_worker_output(owner.parent_id, run_id=owner.run_id, handoff_id=key,
                                             text=text, internal=False, delivery=delivery)
    finally:
        service.close()


@pytest.mark.parametrize("kind", ["durable", "memory", "posted"])
@pytest.mark.parametrize("peer", [False, True])
def test_other_parent_cannot_take_over_billing_or_delivery(tmp_path, kind, peer):
    path = tmp_path / "parents.db"
    with SqliteStore(path) as first:
        a, b = first.new_session("same"), first.new_session("same")
        if kind == "durable":
            induce_pending(first, a)
            first.close()
            first.open()
        elif kind == "memory":
            memory_pending(first, a)
        else:
            assert first.record_worker_usage(a, MEASURED, owner=identity(a))
        with SqliteStore(path) if peer else nullcontext(first) as db:
            replacement = identity(b, "different", "other")
            try:
                db.record_worker_usage(b, replace(MEASURED, complete=True), owner=replacement, source="replacement")
            except PersistenceError:
                pass
            else:
                exported = transfer(db, replacement)
                pytest.fail(f"Reassigned charge, replacement exported={exported}")
            with pytest.raises(PersistenceError):
                transfer(db, replacement)
            assert not db.has_unpriced_worker_turns(b)
            assert db.get_session(b).total_cost_usd == 0
            assert not db.load_turns(b)
        first.retry_worker_usage(a)
        first.retry_worker_usage(a)
    with SqliteStore(path) as reopened:
        reopened.retry_worker_usage(a)
        rows = reopened.audit.query(action="worker.record_usage")
        assert len(rows) == 1 and rows[0]["session_id"] == a
        charge = json.loads(rows[0]["after_state"])
        assert charge["complete"] is False and charge["source_sha256"] is None
        info = reopened.get_session(a)
        assert (info.total_input_tokens, info.total_output_tokens, info.total_cost_usd) == (5, 3, .10)
        assert not reopened.has_unpriced_worker_turns(a)
        for sid in (a, b):
            with pytest.raises(PersistenceError):
                transfer(reopened, identity(sid))
            assert not reopened.load_turns(sid)
        assert not reopened.audit.query(action="worker.export")


@pytest.mark.parametrize("action", ["clear", "delete"])
def test_reset_never_releases_run_id_to_another_parent(tmp_path, action):
    with SqliteStore(tmp_path / "reset.db") as db:
        a, b = db.new_session("same"), db.new_session("same")
        induce_pending(db, a)
        if action == "clear":
            db.clear_session_turns(a)
            assert not db.has_unpriced_worker_turns(a)
            db.retry_worker_usage(a)
            assert db.get_session(a).total_cost_usd == 0
        else:
            db.delete_session(a)
        with pytest.raises(PersistenceError):
            db.record_worker_usage(b, MEASURED, owner=identity(b))
        assert not db.audit.query(action="worker.record_usage")


def test_memory_evidence_does_not_affect_another_database(tmp_path):
    with SqliteStore(tmp_path / "one.db") as first, SqliteStore(tmp_path / "two.db") as second:
        a, b = first.new_session("same"), second.new_session("same")
        memory_pending(first, a)
        assert second.record_worker_usage(b, MEASURED, owner=identity(b))
        first.retry_worker_usage(a)
        assert first.get_session(a).total_cost_usd == second.get_session(b).total_cost_usd == .10


def test_new_parent_cannot_intervene_between_failed_post_and_pending_save(tmp_path):
    path = tmp_path / "atomic.db"
    with SqliteStore(path) as db, SqliteStore(path) as other:
        a, b = db.new_session("a"), db.new_session("b")
        other._db.execute("PRAGMA busy_timeout=0")
        seen = []
        # An independent connection tries to obtain the write lock during each rollback.
        def trace(sql):
            if sql.upper().startswith("ROLLBACK"):
                seen.append("rollback")
            elif seen == ["rollback"]:
                import sqlite3
                try:
                    other._db.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError:
                    seen.append("locked")
                else:
                    seen.append("gap")
                    other._db.rollback()

        db._db.set_trace_callback(trace)
        try:
            induce_pending(db, a)
        finally:
            db._db.set_trace_callback(None)
        assert seen == ["rollback", "locked"]
        with pytest.raises(PersistenceError):
            other.record_worker_usage(b, MEASURED, owner=identity(b))
        db.retry_worker_usage(a)
        assert db.get_session(a).total_cost_usd == .10


@pytest.mark.parametrize("durable", [True, False])
@pytest.mark.parametrize("reuse_original", [True, False])
def test_reset_retires_pending_run_without_reauthorizing_a_new_source(tmp_path, durable, reuse_original):
    path = tmp_path / "retired.db"
    with SqliteStore(path) as db:
        a, b = db.new_session("same"), db.new_session("same")
        (induce_pending if durable else memory_pending)(db, a)
        db.clear_session_turns(a)
        if durable:
            db.close()
            db.open()
        sid = a if reuse_original else b
        replacement = identity(sid, "new", "replacement")
        with pytest.raises(PersistenceError):
            db.record_worker_usage(sid, replace(MEASURED, complete=True), owner=replacement, source="replacement")
        with pytest.raises(PersistenceError):
            transfer(db, replacement)
        db.retry_worker_usage(a)
        assert not db.has_unpriced_worker_turns(a)
        assert not db.audit.query(action="worker.record_usage")
        assert db.get_session(a).total_cost_usd == db.get_session(b).total_cost_usd == 0


@pytest.mark.parametrize("original", ["posted", "pending", "new"])
def test_busy_writer_cannot_create_competing_fallback(tmp_path, original):
    path = tmp_path / "busy.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        a, b = db.new_session("same"), db.new_session("same")
        if original == "pending":
            induce_pending(db, a)
        elif original == "posted":
            db.record_worker_usage(a, MEASURED, owner=identity(a))
        db._db.execute("PRAGMA busy_timeout=0")
        peer._db.execute("BEGIN IMMEDIATE")
        try:
            with pytest.raises(PersistenceError):
                db.record_worker_usage(b, MEASURED, owner=identity(b))
        finally:
            peer._db.rollback()
        assert db.has_unpriced_worker_turns(b) is (original == "new")
        payer = b if original == "new" else a
        db.retry_worker_usage(payer)
        db.retry_worker_usage(payer)
        assert db.get_session(payer).total_cost_usd == .10
        assert not db.has_unpriced_worker_turns(payer)
        assert len(db.audit.query(action="worker.record_usage")) == 1


def test_verified_owner_retains_charge_if_store_becomes_unreadable_mid_post(tmp_path):
    import sqlite3

    with SqliteStore(tmp_path / "unavailable.db") as db:
        a = db.new_session("original")
        offline = False

        def unavailable(action, table, *_):
            nonlocal offline
            if action == sqlite3.SQLITE_INSERT and table == "audit_log":
                offline = True
            if offline and action in (sqlite3.SQLITE_READ, sqlite3.SQLITE_INSERT):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        db._db.set_authorizer(unavailable)
        try:
            with pytest.raises(PersistenceError):
                db.record_worker_usage(a, MEASURED, owner=identity(a))
        finally:
            db._db.set_authorizer(None)
        assert offline and db.has_unpriced_worker_turns(a)
        db.retry_worker_usage(a)
        db.retry_worker_usage(a)
        assert db.get_session(a).total_cost_usd == .10
        assert len(db.audit.query(action="worker.record_usage")) == 1
        assert not db.load_turns(a)
