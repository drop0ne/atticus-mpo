"""Exercise both sides of SQLite's COMMIT and the history visible to real adapters."""
from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from dataclasses import replace
from queue import Queue
from unittest.mock import patch

import pytest

from core.errors import PersistenceError
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from tests.test_auto_spending import paid_response
from tests.test_qt_auto_turns import wait_until_idle
from tests.test_r4_budget import PAID, ManualTurns, QApplication
from tests.test_r5_ownership import identity
from tests.test_worker_read_recovery import measurement, poll_fault

OLD = "discarded-draft-834"
NEW = "current-request-259"


@contextmanager
def period(path, pending):
    with (SqliteStore(path) as db, SqliteStore(path) as peer,
          closing(ConversationService(db)) as svc, closing(ConversationService(peer)) as observer):
        sid = svc.new_session("same")
        other = peer.new_session("same")
        svc.add_user_turn("older")
        svc.clear_transcript()  # An earlier durable marker cannot prove the next clear committed.
        original = svc.add_user_turn(OLD)
        assert observer.load_session(sid) == [original]
        owner = identity(sid)
        db.bind_worker_execution(owner)
        if pending:
            with poll_fault(db, peer, "insert"), pytest.raises(PersistenceError):
                db.record_worker_usage(sid, measurement(owner), owner=owner)
            assert not peer.audit.query(action="worker.pending_usage")
        else:
            assert db.record_worker_usage(sid, measurement(owner), owner=owner)
        assert peer.has_unpriced_worker_turns(sid) == pending
        yield db, peer, svc, observer, original
        assert peer.get_session(other).total_cost_usd == 0
        assert not peer.load_turns(other)


class CommitProbe:
    """Count only the reset's COMMIT instructions. Inject one interrupt, never a retry."""

    def __init__(self, stop=None, deny=False):
        self.stop = stop
        self.deny = deny
        self.ticks = self.denials = 0
        self.reset = self.committing = self.fired = False

    def trace(self, sql):
        if "session.clear_turns" in sql and "INSERT" in sql.upper():
            self.reset = True
        self.committing = self.reset and sql.strip().upper() == "COMMIT"

    def progress(self):
        if self.committing and not self.fired:
            self.ticks += 1
            if self.ticks == self.stop:
                self.fired = True
                return 1
        return 0

    def authorize(self, action, table, *_):
        if self.deny and self.fired and action == sqlite3.SQLITE_READ and table == "audit_log":
            self.denials += 1
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    @contextmanager
    def watch(self, store):
        db = store._db
        db.set_authorizer(self.authorize)
        db.set_trace_callback(self.trace)
        db.set_progress_handler(self.progress, 1)
        try:
            yield
        finally:
            db.set_progress_handler(None, 0)
            db.set_trace_callback(None)
            db.set_authorizer(None)
        assert self.ticks > 1
        assert self.fired == (self.stop is not None)
        assert not db.in_transaction


@pytest.fixture(scope="module")
def tail(tmp_path_factory):
    positions = {}
    for pending in (False, True):
        probe = CommitProbe()
        path = tmp_path_factory.mktemp("measure") / "reset.db"
        with period(path, pending) as (db, _, svc, _, _), probe.watch(db):
            svc.clear_transcript()
        positions[pending] = probe.ticks
    return positions


@pytest.mark.parametrize("pending", [False, True], ids=["posted", "pending"])
@pytest.mark.parametrize("commit", [False, True], ids=["rollback", "committed"])
def test_interrupted_clear_follows_durable_outcome(tmp_path, tail, pending, commit):
    with period(tmp_path / "reset.db", pending) as (db, peer, svc, observer, old):
        sid = svc.session_id
        probe = CommitProbe(tail[pending] - int(not commit))
        with probe.watch(db):
            if commit:
                svc.clear_transcript()
            else:
                with pytest.raises(PersistenceError):
                    svc.clear_transcript()
        expected = [] if commit else [old]
        assert len(peer.audit.query(action="session.clear_turns")) == 1 + int(commit)
        assert len(peer.audit.query(action="worker.retire")) == int(commit and pending)
        assert peer.load_turns(sid) == svc.get_transcript() == observer.get_transcript() == expected
        assert peer.has_unpriced_worker_turns(sid) == (pending and not commit)
        peer.retry_worker_usage(sid)
        db.retry_worker_usage(sid)
        assert not peer.has_unpriced_worker_turns(sid)
        assert peer.get_session(sid).total_cost_usd == (0 if commit else .10)
        assert len(peer.audit.query(action="worker.record_usage")) == int(not commit or not pending)
    with SqliteStore(tmp_path / "reset.db") as reopened, pytest.raises(PersistenceError):
        reopened.bind_worker_execution(replace(identity(sid), objective="replacement"))


@pytest.mark.parametrize("pending", [False, True], ids=["posted", "pending"])
@pytest.mark.parametrize("commit", [False, True], ids=["rollback", "committed"])
def test_recovery_read_failure_blocks_history_until_proven(tmp_path, tail, pending, commit):
    with period(tmp_path / "uncertain.db", pending) as (db, peer, svc, observer, old):
        sid = svc.session_id
        probe = CommitProbe(tail[pending] - int(not commit), deny=True)
        with probe.watch(db):
            with pytest.raises(PersistenceError):
                svc.clear_transcript()
            assert probe.denials
            with pytest.raises(PersistenceError):
                TranscriptManager(svc).get_committed_typed_turns()
            assert db.verified_spend(sid) is None
            with pytest.raises(PersistenceError):
                db.retry_worker_usage(sid)
        expected = [] if commit else [old]
        assert peer.load_turns(sid) == expected
        if commit:
            # Reconciliation must not repeat the DELETE or rely on an empty transcript.
            later = replace(old, text="later")
            peer.append_turn(sid, later)
            expected.append(later)
        assert svc.get_transcript() == observer.get_transcript() == expected
        db.retry_worker_usage(sid)
        peer.retry_worker_usage(sid)
        assert len(peer.audit.query(action="session.clear_turns")) == 1 + int(commit)
        assert peer.load_turns(sid) == expected
        assert not peer.has_unpriced_worker_turns(sid)
        assert peer.get_session(sid).total_cost_usd == (0 if commit else .10)
        assert len(peer.audit.query(action="worker.record_usage")) == int(not commit or not pending)


@pytest.mark.parametrize("route", ["Send", "Step", "Auto", "legacy"])
@pytest.mark.parametrize("stage", ["clean", "rollback", "committed", "clean-peer", "interrupted-peer"])
def test_outgoing_body_obeys_reset(tmp_path, tail, route, stage):
    app = QApplication.instance() or QApplication([])
    with (period(tmp_path / "request.db", False) as (db, peer, svc, observer, _),
          patch("providers.openai_provider.OpenAI") as sdk):
        cloud = sdk.return_value.chat.completions.create
        cloud.return_value = paid_response()
        active, store = (observer, peer) if stage.endswith("-peer") else (svc, db)
        with closing(ManualTurns(active, TranscriptManager(active), store)) as ctl:
            probe = CommitProbe(None if stage.startswith("clean") else tail[False] - int(stage == "rollback"))
            with probe.watch(db):
                try:
                    svc.clear_transcript()
                except PersistenceError:
                    reported = False
                else:
                    reported = True
            if route == "legacy":
                active.add_user_turn(NEW)
                active.request_turn(PAID.starter_provider, PAID, Queue())
                active.close()
            elif route == "Send":
                ctl.send(PAID.starter_provider, PAID, NEW)
            elif route == "Step":
                ctl.bridge_step(PAID, NEW)
            else:
                ctl.bridge_auto(PAID, NEW)
            wait_until_idle(app, ctl)
        cloud.assert_called_once()
        messages = str(cloud.call_args.kwargs["messages"])
        assert NEW in messages
        assert (OLD in messages) == (stage == "rollback")
        assert reported == (stage != "rollback")
        assert len(peer.audit.query(action="session.clear_turns")) == (1 if stage == "rollback" else 2)


@pytest.mark.parametrize("route", ["Send", "Step", "Auto"])
def test_uncertain_history_blocks_even_unlimited_requests(tmp_path, tail, route):
    app = QApplication.instance() or QApplication([])
    cfg = replace(PAID, max_spend_usd=None)
    with (period(tmp_path / "unknown.db", False) as (db, _, svc, _, _),
          patch("providers.openai_provider.OpenAI") as sdk,
          closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl):
        cloud = sdk.return_value.chat.completions.create
        cloud.return_value = paid_response()
        notice = []
        ctl.status.connect(notice.append)
        probe = CommitProbe(tail[False], deny=True)
        with probe.watch(db):
            with pytest.raises(PersistenceError):
                svc.clear_transcript()
            try:
                if route == "Send":
                    ctl.send(cfg.starter_provider, cfg, NEW)
                elif route == "Step":
                    ctl.bridge_step(cfg, NEW)
                else:
                    ctl.bridge_auto(cfg, NEW)
            except (PersistenceError, ValueError) as exc:
                notice.append(str(exc))
            wait_until_idle(app, ctl)
            cloud.assert_not_called()
            assert probe.denials and notice and notice[-1]


@pytest.mark.parametrize("reload", [False, True], ids=["cached", "explicit-load"])
def test_implicit_cursor_cannot_repopulate_cleared_history(tmp_path, reload):
    with period(tmp_path / "cursor.db", False) as (_, peer, svc, observer, _):
        sid = svc.session_id
        with closing(peer._db.execute("SELECT id FROM sessions")) as cursor:
            assert cursor.fetchone() and not peer._db.in_transaction
            svc.clear_transcript()
            # A retained cursor pins this connection to the preceding WAL snapshot.
            assert peer._db.execute("SELECT text FROM turns WHERE session_id=?", (sid,)).fetchone()[0] == OLD
            try:
                visible = observer.load_session(sid) if reload else observer.get_transcript()
            except PersistenceError:
                pass  # A visible refusal is acceptable while a fresh view is unavailable.
            else:
                assert not visible
        assert not observer.get_transcript()
        assert not peer.load_turns(sid)


@pytest.mark.parametrize("route", ["Auto", "empty Step"])
def test_reset_cannot_separate_seed_capture_from_dispatch(tmp_path, route):
    app = QApplication.instance() or QApplication([])
    with (period(tmp_path / "seed.db", False) as (db, peer, svc, _, _),
          patch("providers.openai_provider.OpenAI") as sdk):
        cloud = sdk.return_value.chat.completions.create
        cloud.return_value = paid_response()
        transcript = TranscriptManager(svc)
        read_history = transcript.get_committed_typed_turns
        attempts = []

        def interleave():
            seed = read_history()
            if not attempts:
                assert [turn.text for turn in seed] == [OLD]
                try:
                    peer.clear_session_turns(svc.session_id)
                except PersistenceError:
                    attempts.append("refused")
                else:
                    attempts.append("cleared")
            return seed

        with (closing(ManualTurns(svc, transcript, db)) as ctl,
              patch.object(transcript, "get_committed_typed_turns", side_effect=interleave)):
            if route == "Auto":
                ctl.bridge_auto(PAID, NEW)
            else:
                ctl.bridge_step(PAID, "")
            wait_until_idle(app, ctl)
        cloud.assert_called_once()
        messages = str(cloud.call_args.kwargs["messages"])
        if route == "Auto":
            assert NEW in messages
        assert (OLD in messages) == (attempts == ["refused"])
        assert attempts == ["refused"]
        peer.clear_session_turns(svc.session_id)
        assert not svc.get_transcript()


def test_legacy_reset_cannot_split_snapshot_and_request(tmp_path):
    with (period(tmp_path / "legacy.db", False) as (_, peer, svc, _, _),
          patch("providers.openai_provider.OpenAI") as sdk):
        sid = svc.session_id
        attempts = []

        def before_request(**kwargs):
            # Executed on the provider thread after history capture, before sending.
            try:
                peer.clear_session_turns(sid)
            except PersistenceError:
                attempts.append("refused")
            else:
                attempts.append("cleared")
            return sdk.return_value

        sdk.side_effect = before_request
        cloud = sdk.return_value.chat.completions.create
        cloud.return_value = paid_response()
        svc.request_turn(PAID.starter_provider, PAID, Queue())
        svc.close()
        cloud.assert_called_once()
        assert OLD in str(cloud.call_args.kwargs["messages"])
        assert attempts == ["refused"]
        peer.clear_session_turns(sid)
        assert not svc.get_transcript()


def test_legacy_launch_failure_releases_history(tmp_path):
    with (period(tmp_path / "launch.db", False) as (_, peer, svc, _, _),
          patch("providers.openai_provider.OpenAI") as sdk,
          patch("threading.Thread.start", side_effect=RuntimeError("startup failed"))):
        with pytest.raises(RuntimeError, match="startup failed"):
            svc.request_turn(PAID.starter_provider, PAID, Queue())
        sdk.assert_not_called()
        assert not svc.busy
        peer.clear_session_turns(svc.session_id)
        assert not svc.get_transcript()
