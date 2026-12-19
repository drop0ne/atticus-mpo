"""A peer settling a charge must never create a transient spending allowance."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from dataclasses import replace
from unittest.mock import patch

import pytest

from persistence.sqlite_store import SqliteStore, TurnUsageReceipt
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun
from tests.test_auto_spending import deny_reads, paid_response
from tests.test_qt_auto_turns import wait_until_idle
from tests.test_r4_budget import PAID, ManualTurns, QApplication, drain
from tests.test_worker_read_recovery import assert_billed_once
from tests.test_worker_retirement import FAULTS, unpaid_worker

START = replace(PAID, max_spend_usd=.05)
CONTINUE = replace(PAID, max_spend_usd=.15, max_bridge_turns=2)


@pytest.fixture
def cloud():
    with patch("providers.openai_provider.OpenAI") as sdk:
        call = sdk.return_value.chat.completions.create
        call.return_value = paid_response()
        yield call


@contextmanager
def peer_at_admission(db, peer, sid, schedule, cloud, *, new_charge=False):
    """Advance a second connection on another thread. Preserve both real read results."""
    assert db._db is not peer._db
    initial = .10 if new_charge else 0.
    final = initial + .10
    assert db.get_session(sid).total_cost_usd == initial
    transitions = []

    def settle():
        if new_charge:
            bill = TurnUsageReceipt("peer", 1, "openai", "gpt-4o", 20_000, 0, .10, False)
            assert peer.record_worker_usage(sid, bill)
        else:
            peer.retry_worker_usage(sid)
            peer.retry_worker_usage(sid)
        return peer.get_session(sid).total_cost_usd

    # The comparison tree has a separate receipt check after reading the session.
    # On the corrected tree interleave immediately before the coherent read.
    gate = getattr(db, "verified_spend", db.has_unpriced_auto_turns)
    get_session = db.get_session
    with ThreadPoolExecutor(max_workers=1) as pool:
        def post():
            transitions.append(("settled", pool.submit(settle).result(timeout=5)))

        def session(*args, **kwargs):
            result = get_session(*args, **kwargs)
            if not any(event == "read" for event, _ in transitions):
                # A plan may already reject an over-limit session before the final gate.
                transitions.append(("read", result.total_cost_usd))
            return result

        def check(*args, **kwargs):
            if not any(event == "read" for event, _ in transitions):
                session(sid)  # Observe the boundary if the gate needs no prior metadata.
            if schedule == "between" and len(transitions) == 1:
                post()
            return gate(*args, **kwargs)

        if schedule == "before":
            post()
        try:
            with patch.object(db, "get_session", session), patch.object(db, gate.__name__, check):
                yield
        finally:
            # Record the schedule and transport count even on a false admission.
            if schedule == "after":
                post()
            expected = [("settled", final), ("read", final)] if schedule == "before" else [
                ("read", initial), ("settled", final),
            ]
            assert transitions == expected
            assert cloud.call_count == 1, transitions
            assert db.get_session(sid).total_cost_usd == final


@pytest.mark.parametrize("schedule", ["before", "between", "after"])
@pytest.mark.parametrize(("route", "fault"), [
    *(("Worker", fault) for fault in FAULTS),
    *((route, fault) for route in ("Send", "Step", "Auto") for fault in ("interrupt", "durable")),
])
def test_pending_to_over_limit_never_permits_dispatch(tmp_path, cloud, route, fault, schedule):
    path = tmp_path / "settlement.db"
    app = QApplication.instance() or QApplication([])
    with SqliteStore(path) as peer:
        with SqliteStore(path) as first:
            sid, other = first.new_session("same"), first.new_session("same")
            plan = plan_worker(START, first.get_session(sid), (), "next", turn_limit=1,
                               has_unpriced_turns=first.has_unpriced_auto_turns(sid))
            owner = unpaid_worker(first, peer, sid, fault)
            cloud.assert_called_once()
        with SqliteStore(path) as db, closing(ConversationService(db)) as svc:
            svc.load_session(sid)
            assert db.has_unpriced_worker_turns(sid)
            with (closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl,
                  peer_at_admission(db, peer, sid, schedule, cloud),
                  pytest.raises(ValueError, match="spend")):
                if route == "Worker":
                    run = WorkerRun(plan, plan.build_worker(), svc, db)
                    run.worker.start()
                    drain(run)
                elif route == "Send":
                    ctl.send(START.starter_provider, START, "draft")
                elif route == "Step":
                    ctl.bridge_step(START, "draft")
                else:
                    ctl.bridge_auto(START, "draft")
                wait_until_idle(app, ctl)
            assert_billed_once(db, owner, other)


@pytest.mark.parametrize("schedule", ["before", "between"])
def test_resume_observes_peer_charge(tmp_path, cloud, schedule):
    path = tmp_path / "resume.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc:
        sid = svc.new_session("paused")
        plan = plan_worker(CONTINUE, db.get_session(sid), (), "first")
        run = WorkerRun(plan, plan.build_worker(), svc, db)
        run.worker.start()
        try:
            drain(run, paused=True)
            with (peer_at_admission(db, peer, sid, schedule, cloud, new_charge=True),
                  pytest.raises(ValueError, match="spend")):
                run.resume("next")
                drain(run)
            assert run.snapshot().can_resume and not run.snapshot().instructions
        finally:
            if not run.snapshot().terminal:
                run.discard()
                drain(run)
        assert len(db.audit.query(action="worker.record_usage")) == 2
        assert not db.load_turns(sid)


@pytest.mark.parametrize("schedule", ["before", "between"])
def test_auto_continuation_observes_peer_charge(tmp_path, cloud, schedule):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "continuation.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc:
        sid = svc.new_session("continuation")
        commit = svc.commit_auto_response
        with closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl, ExitStack() as checks:
            def save(*args, **kwargs):
                result = commit(*args, **kwargs)
                if kwargs["turn_number"] == 1:
                    checks.enter_context(peer_at_admission(db, peer, sid, schedule, cloud, new_charge=True))
                return result

            ctl.bridge_auto(CONTINUE, "draft")
            worker = ctl._worker
            with (patch.object(svc, "commit_auto_response", save),
                  patch.object(worker, "acknowledge_turn", wraps=worker.acknowledge_turn) as ack):
                wait_until_idle(app, ctl)
        ack.assert_called_once()
        assert ack.call_args.kwargs["saved"] and "spend" in ack.call_args.kwargs["stop_reason"]
    with SqliteStore(path) as reopened:
        assert len(reopened.audit.query(action="bridge_auto.record_turn")) == 1
        assert len(reopened.audit.query(action="worker.record_usage")) == 1
        assert [t.text for t in reopened.load_turns(sid)] == ["draft", "paid"]
        assert reopened.get_session(sid).total_cost_usd == .20


@pytest.mark.parametrize("snapshot", ["transaction", "cursor"])
def test_frozen_worker_refuses_old_wal_snapshot(tmp_path, cloud, snapshot):
    path = tmp_path / "snapshot.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc:
        sid, other = db.new_session("same"), db.new_session("same")
        plan = plan_worker(START, db.get_session(sid), (), "next")
        owner = unpaid_worker(db, peer, sid, "interrupt")
        # An unfinished SELECT pins an implicit read snapshot even though
        # sqlite3.Connection.in_transaction reports False.
        explicit = snapshot == "transaction"
        cursor = db._db.execute("BEGIN" if explicit else "SELECT id FROM sessions")
        try:
            assert db._db.in_transaction is explicit
            assert db.get_session(sid).total_cost_usd == 0
            peer.retry_worker_usage(sid)
            assert peer.get_session(sid).total_cost_usd == .10
            assert db.get_session(sid).total_cost_usd == 0
            with pytest.raises(ValueError, match="spend"):
                WorkerRun(plan, plan.build_worker(), svc, db)
            assert db._db.in_transaction is explicit
            if not explicit:
                assert {row["id"] for row in cursor} == {sid, other}
        finally:
            cursor.close()
            db._db.rollback()
        cloud.assert_called_once()
        assert_billed_once(db, owner, other)


def test_frozen_worker_cannot_bypass_unreadable_receipts(tmp_path, cloud):
    with SqliteStore(tmp_path / "denied.db") as db, closing(ConversationService(db)) as svc:
        sid = svc.new_session("parent")
        plan = plan_worker(START, db.get_session(sid), (), "next")
        db._db.set_authorizer(deny_reads("audit_log"))
        try:
            with pytest.raises(ValueError, match="spend"):
                WorkerRun(plan, plan.build_worker(), svc, db)
        finally:
            db._db.set_authorizer(None)
        cloud.assert_not_called()
