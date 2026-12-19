"""Offline accounting failures after a measured ordinary or Auto response."""
from __future__ import annotations

import gc
import sqlite3
import weakref
from contextlib import closing
from dataclasses import replace
from unittest.mock import patch

import pytest

from core.errors import PersistenceError
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from tests.test_auto_hold import request_once
from tests.test_auto_spending import paid_response
from tests.test_interrupted_reset import CommitProbe
from tests.test_ordinary_settlement import BILL, FINITE, request
from tests.test_qt_auto_turns import wait_until_idle
from tests.test_r4_budget import PAID, ManualTurns, QApplication
from tests.test_worker_retirement import unpaid_worker


@pytest.fixture
def cloud():
    with patch("providers.openai_provider.OpenAI") as sdk:
        call = sdk.return_value.chat.completions.create
        call.return_value = paid_response()
        yield call


def ordinary(path, app, route, timing, fault):
    with (SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc,
          closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl):
        sid = svc.new_session("same")
        other = peer.new_session("same")
        if timing == "recover":
            unpaid_worker(db, peer, sid, "read")
        reached, writes, held, interrupted = [], [], [], []
        commit = svc.commit_manual_response

        def settle(*args, **kwargs):
            if timing == "post":
                assert peer.record_worker_usage(sid, BILL)
            if timing == "recover":
                peer.retry_worker_usage(sid)
            reached.append(peer.get_session(sid).total_cost_usd)
            return commit(*args, **kwargs)

        def trace(sql):
            if sql.startswith("UPDATE sessions SET total_tokens="):
                writes.append(True)
            if (fault in ("busy", "released") and sql == "BEGIN IMMEDIATE"
                    and not held and len(peer.load_turns(sid)) == 2):
                peer._db.execute("BEGIN IMMEDIATE")
                held.append(peer._db.in_transaction)
                if fault == "released":
                    peer._db.rollback()

        def interrupt():
            if fault == "interrupt" and writes and not interrupted:
                interrupted.append(True)
                return 1
            return 0

        if fault == "abort":
            db._db.execute("""CREATE TEMP TRIGGER refuse BEFORE UPDATE OF total_input_tokens ON sessions
                              BEGIN SELECT RAISE(ABORT, 'usage'); END""")
        db._db.execute("PRAGMA busy_timeout=15")
        db._db.set_trace_callback(trace)
        db._db.set_progress_handler(interrupt, 1)
        try:
            with patch.object(svc, "commit_manual_response", settle):
                request(ctl, replace(FINITE, max_spend_usd=None) if timing == "recover" else FINITE, route)
                wait_until_idle(app, ctl)
            assert peer._db.in_transaction == (fault == "busy")
        finally:
            db._db.set_trace_callback(None)
            db._db.set_progress_handler(None, 0)
            peer._db.rollback()
        assert reached == [0 if timing == "solo" else .10]
        assert bool(writes) == (fault != "busy")
        assert interrupted == [True] * (fault == "interrupt")
        assert held == [True] * (fault in ("busy", "released"))
        assert [turn.text for turn in db.load_turns(sid)] == ["draft", "paid"]
        for store in (peer, db):
            store.retry_worker_usage(sid)
        return sid, other, weakref.ref(db), weakref.ref(peer)


@pytest.mark.parametrize("route", ["Send", "Step"])
@pytest.mark.parametrize(("timing", "fault"), [
    *((timing, fault) for timing in ("solo", "post", "recover")
      for fault in ("clean", "interrupt", "abort")),
    ("post", "busy"), ("post", "released"),
])
def test_only_usage_failed_after_ordinary_append(tmp_path, cloud, route, timing, fault):
    path = tmp_path / "ordinary.db"
    app = QApplication.instance() or QApplication([])
    sid, other, owner, peer = ordinary(path, app, route, timing, fault)
    gc.collect()
    assert owner() is None and peer() is None
    saved = fault in ("clean", "released")
    with SqliteStore(path) as fresh:
        count = int(saved) + int(timing != "solo")
        info = fresh.get_session(sid)
        assert (info.total_input_tokens, info.total_cost_usd) == (count * 20_000, count * .10)
        assert [t.text for t in fresh.load_turns(sid)] == ["draft", "paid"]
        assert fresh.verified_spend(other) == 0
        assert fresh.has_unpriced_worker_turns(sid) == (not saved)
        with pytest.raises(ValueError, match="spend"):
            request_once(fresh, sid, app, route, replace(FINITE, max_spend_usd=.05 if timing == "solo" else .15))
        assert cloud.call_count == 1 + int(timing == "recover")
        fresh.clear_session_turns(sid)
        assert fresh.verified_spend(sid) == 0
        assert not fresh.load_turns(sid)


def failed_auto(path, app, fault):
    with (SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc,
          closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl):
        sid = svc.new_session("same")
        db._db.execute("PRAGMA busy_timeout=15")
        if fault == "confirmation":
            db._db.execute("""CREATE TEMP TRIGGER refuse BEFORE INSERT ON audit_log
                            WHEN NEW.action='bridge_auto.commitment' AND NEW.target_id=NEW.correlation_id||':2'
                            BEGIN SELECT RAISE(ABORT, 'fixture'); END""")
        save = svc.commit_auto_response
        attempts = []

        def settle(*args, **kwargs):
            attempts.append((kwargs["turn_number"], kwargs["input_tokens"], kwargs["cost_usd"]))
            if kwargs["turn_number"] == 2:
                if fault == "service":
                    raise PersistenceError("Unavailable")
                if fault == "busy":
                    peer._db.execute("BEGIN IMMEDIATE")
                    assert peer._db.in_transaction
            try:
                return save(*args, **kwargs)
            finally:
                peer._db.rollback()

        ctl.bridge_auto(replace(FINITE, max_bridge_turns=3), "start")
        worker = ctl._worker
        with (patch.object(svc, "commit_auto_response", settle),
              patch.object(worker, "acknowledge_turn", wraps=worker.acknowledge_turn) as ack):
            wait_until_idle(app, ctl)
        assert attempts == [(1, 20_000, .10), (2, 20_000, .10)]
        assert [c.kwargs["saved"] for c in ack.call_args_list] == [True, fault == "clean"]
        assert ack.call_args.kwargs["stop_reason"]
        assert db.has_unpriced_auto_turns(sid) == (fault != "clean")
        return sid


@pytest.mark.parametrize("route", ["Send", "Step", "Auto", "Worker"])
@pytest.mark.parametrize("fault", ["busy", "confirmation", "service", "clean"])
def test_auto_failed_save_keeps_negative_ack_and_finite_hold(tmp_path, cloud, route, fault):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "auto.db"
    sid = failed_auto(path, app, fault)
    gc.collect()
    count = 1 + int(fault == "clean")
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        for store in (peer, db):
            store.retry_worker_usage(sid)
        with pytest.raises(ValueError, match="spend"):
            request_once(db, sid, app, route, FINITE)
        assert cloud.call_count == 2
        assert [turn.text for turn in peer.load_turns(sid)] == ["start", *(["paid"] * count)]
        assert len(peer.audit.query(action="bridge_auto.record_turn")) == count
        info = peer.get_session(sid)
        assert (info.total_input_tokens, info.total_cost_usd) == (20_000 * count, .10 * count)
        peer._db.execute("""CREATE TEMP TRIGGER refuse BEFORE INSERT ON audit_log
                            WHEN NEW.action='session.clear_turns' BEGIN SELECT RAISE(ABORT, 'fixture'); END""")
        with pytest.raises(PersistenceError):
            peer.clear_session_turns(sid)
        assert db.has_unpriced_auto_turns(sid) == (fault != "clean")
        db.clear_session_turns(sid)
        assert peer.verified_spend(sid) == 0
        request_once(peer, sid, app, route, FINITE)
        assert cloud.call_count == 3 and db.get_session(sid).total_cost_usd == .10


class UsageCommit(CommitProbe):
    def trace(self, sql):
        if sql.startswith("UPDATE sessions SET total_tokens="):
            self.reset = True
        self.committing = self.reset and sql == "COMMIT"
        if self.committing:
            self.reset = False  # Do not count any best-effort audit transaction.


def save_response(svc, sid, auto):
    if auto:
        svc.commit_auto_response(sid, run_id="attempt", turn_number=1, provider=PAID.starter_provider,
                                 model_id="gpt-4o", text="answer", input_tokens=20_000,
                                 output_tokens=3, cost_usd=.10, complete=True)
    else:
        svc.commit_manual_response(sid, PAID.starter_provider, "answer", 20_000, 3, .10)


@pytest.mark.parametrize("auto", [False, True])
@pytest.mark.parametrize("durable", [False, True])
def test_interrupt_at_measured_commit_boundary(tmp_path, auto, durable):
    measure = UsageCommit()
    with SqliteStore(tmp_path / "count.db") as db, closing(ConversationService(db)) as svc:
        sid = svc.new_session("measure")
        with measure.watch(db):
            save_response(svc, sid, auto)
    path = tmp_path / "interrupted.db"
    probe = UsageCommit(measure.ticks - int(not durable))
    with SqliteStore(path) as db, closing(ConversationService(db)) as svc:
        sid = svc.new_session("interrupted")
        with probe.watch(db):
            if durable:
                save_response(svc, sid, auto)
            else:
                with pytest.raises(PersistenceError):
                    save_response(svc, sid, auto)
        assert [t.text for t in svc.get_transcript()] == ["answer"] * int(durable or not auto)
    with SqliteStore(path) as reopened:
        reopened.retry_worker_usage(sid)
        reopened.retry_worker_usage(sid)
        assert [t.text for t in reopened.load_turns(sid)] == ["answer"] * int(durable or not auto)
        info = reopened.get_session(sid)
        assert (info.total_input_tokens, info.total_output_tokens, info.total_cost_usd) == (
            (20_000, 3, .10) if durable else (0, 0, 0.)
        )
        assert reopened.has_unpriced_worker_turns(sid) == (not durable)
        reopened.clear_session_turns(sid)


@pytest.mark.parametrize("auto", [False, True])
@pytest.mark.parametrize("worker_post", [False, True])
def test_billing_only_retry_never_replays_output_or_counts_backfill_twice(tmp_path, auto, worker_post):
    path = tmp_path / "retry.db"
    with SqliteStore(path) as db, closing(ConversationService(db)) as svc:
        sid, other = svc.new_session("same"), db.new_session("same")
        db._db.execute("""CREATE TEMP TRIGGER refuse BEFORE UPDATE OF total_input_tokens ON sessions
                          BEGIN SELECT RAISE(IGNORE); END""")
        with pytest.raises(PersistenceError):
            save_response(svc, sid, auto)
        assert db.has_unpriced_worker_turns(sid)
        with pytest.raises(PersistenceError):
            db.retry_response_usage(sid)
        assert db.get_session(sid).total_input_tokens == 0
    with SqliteStore(path) as peer, SqliteStore(path) as second:
        if worker_post:
            assert peer.record_worker_usage(sid, replace(BILL, output_tokens=5))
        assert second.verified_spend(sid) is None
        peer.retry_response_usage(other)
        assert peer.verified_spend(other) == 0 and peer.verified_spend(sid) is None
        before = peer.load_turns(sid)
        assert [t.text for t in before] == ["answer"] * int(not auto)
        second.retry_response_usage(sid)
        peer.retry_response_usage(sid)
        assert not second.has_unpriced_auto_turns(sid)
        assert peer.load_turns(sid) == before
        assert not peer.audit.query(action="bridge_auto.record_turn", session_id=sid)
        assert not peer.audit.query(action="bridge_auto.commitment", session_id=sid)
        if auto:
            with closing(ConversationService(peer)) as svc:
                svc.load_session(sid)
                with pytest.raises(PersistenceError, match="already"):
                    save_response(svc, sid, auto)
                assert peer.load_turns(sid) == before
    with SqliteStore(path) as reopened:
        info = reopened.get_session(sid)
        assert info.total_output_tokens == info.total_tokens == 3 + 5 * worker_post
        assert info.total_input_tokens == 20_000 * (1 + worker_post)
        assert info.total_cost_usd == .10 * (1 + worker_post)
        assert not reopened.has_unpriced_worker_turns(sid)


@pytest.mark.parametrize("auto", [False, True])
@pytest.mark.parametrize("durable", [False, True])
def test_billing_retry_resolves_uncertain_original_commit(tmp_path, auto, durable):
    measure = UsageCommit()
    with SqliteStore(tmp_path / "measure.db") as db, closing(ConversationService(db)) as svc:
        sid = svc.new_session("measure")
        with measure.watch(db):
            save_response(svc, sid, auto)
    probe = UsageCommit(measure.ticks - int(not durable), deny=True)
    path = tmp_path / "unresolved.db"
    with SqliteStore(path) as db, closing(ConversationService(db)) as svc:
        sid = svc.new_session("target")
        with probe.watch(db), pytest.raises(PersistenceError):
            save_response(svc, sid, auto)
        assert db.has_unpriced_auto_turns(sid)
        assert probe.denials
        assert db.get_session(sid).total_cost_usd == (.10 if durable else 0)
    with SqliteStore(path) as peer:
        before = peer.load_turns(sid)
        assert [t.text for t in before] == ["answer"] * int(not auto or durable)
        peer.retry_response_usage(sid)
        peer.retry_response_usage(sid)
        assert peer.load_turns(sid) == before
        info = peer.get_session(sid)
        assert (info.total_input_tokens, info.total_output_tokens, info.total_cost_usd) == (20_000, 3, .10)
        assert not peer.has_unpriced_worker_turns(sid)
        assert len(peer.audit.query(action="bridge_auto.record_turn", session_id=sid)) == int(auto and durable)


@pytest.mark.parametrize("fault", ["closed", "sessions", "turns"])
def test_unavailable_owner_before_append_preserves_measurement(tmp_path, fault):
    """An already measured result cannot depend on a successful metadata read."""
    path = tmp_path / "before-append.db"
    with (SqliteStore(path) as db, SqliteStore(path) as peer,
          closing(ConversationService(db)) as svc):
        sid, other = svc.new_session("same"), peer.new_session("same")
        denied = []

        def refuse(op, table, *_):
            if op == sqlite3.SQLITE_READ and table == fault:
                denied.append(table)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        if fault == "turns":
            peer.clear_session_turns(sid)  # Force reloading this stale view before append.
        db.hold_manual(sid)
        try:
            if fault == "closed":
                db.close()
            else:
                db._db.set_authorizer(refuse)
            with pytest.raises((PersistenceError, sqlite3.Error)):
                save_response(svc, sid, False)
            assert bool(denied) == (fault != "closed")
            assert peer.has_unpriced_auto_turns(sid)
            assert peer.verified_spend(other) == 0
            assert not peer.load_turns(sid)
        finally:
            db.release_manual(sid)
    with SqliteStore(path) as reopened:
        reopened.retry_response_usage(sid)
        reopened.retry_response_usage(sid)
        assert not reopened.load_turns(sid)
        info = reopened.get_session(sid)
        assert (info.total_input_tokens, info.total_output_tokens, info.total_cost_usd) == (20_000, 3, .10)
        assert not reopened.has_unpriced_auto_turns(sid)
