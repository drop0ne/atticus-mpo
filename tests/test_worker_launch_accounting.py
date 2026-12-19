"""Recheck delayed Worker launches and keep queued measurements across store closure."""
from __future__ import annotations

import gc
import json
import weakref
from contextlib import closing, nullcontext
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core.errors import PersistenceError
from core.events import TURN_COMPLETED
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.operator_worker_registry import OperatorWorkerRegistry
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun
from tests.test_r4_accounting import MEASURED, induce_pending
from tests.test_r5_ownership import memory_pending
from tests.test_worker_measurements import CLOUD, drain
from tests.test_worker_read_recovery import assert_blocked, poll_fault, reject_replacement
from tests.test_worker_reset_lifecycle import pause_after_one


@pytest.fixture
def transport():
    with patch("providers.openai_provider.OpenAI") as sdk:
        call = sdk.return_value.chat.completions.create
        call.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="private result"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=20_000, completion_tokens=0),
        )
        yield call


def prepare(db, svc, sid, cap, turns=1):
    plan = plan_worker(replace(CLOUD, max_spend_usd=cap), db.get_session(sid), (),
                       "private objective", turn_limit=turns)
    return WorkerRun(plan, plan.build_worker(), svc, db)


def finish(registry, run):
    assert registry.active is run
    drain(run)
    assert registry.poll()[1].terminal and registry.active is None
    registry.forget(run)


@pytest.mark.parametrize("cap", [.05, .10, .15])
@pytest.mark.parametrize("second_store", [False, True])
@pytest.mark.parametrize("schedule", ["deferred", "retry", "late"])
def test_registry_rechecks_after_another_worker_settles(tmp_path, transport, cap, second_store, schedule):
    path = tmp_path / "serial.db"
    entered, release = Event(), Event()

    def reply(**kwargs):
        if transport.call_count == 1:
            entered.set()
            assert release.wait(5)
        return transport.return_value

    transport.side_effect = reply
    with (SqliteStore(path) as first, SqliteStore(path) as peer, closing(ConversationService(first)) as svc,
          closing(ConversationService(peer)) as other):
        sid = svc.new_session("parent")
        other.load_session(sid)
        db, service = (peer, other) if second_store else (first, svc)
        registry = OperatorWorkerRegistry()
        running = prepare(first, svc, sid, cap)
        with registry.launch(running):
            pass
        try:
            assert entered.wait(5)
            assert db.get_session(sid).total_cost_usd == 0
            if schedule != "late":
                candidate = prepare(db, service, sid, cap)
                if schedule == "retry":
                    with pytest.raises(ValueError, match="active"), registry.launch(candidate):
                        pytest.fail("Competing launch began setup")
                assert registry.active is running
        finally:
            release.set()
        finish(registry, running)
        assert db.get_session(sid).total_cost_usd == .10
        assert len(db.audit.query(action="worker.record_usage")) == transport.call_count == 1
        if schedule == "late" and cap <= .10:
            with pytest.raises(ValueError, match="spend"):
                prepare(db, service, sid, cap)
        else:
            if schedule == "late":
                candidate = prepare(db, service, sid, cap)
            try:
                with registry.launch(candidate):
                    assert registry.active is candidate
            except ValueError as exc:
                assert cap <= .10 and "spend" in str(exc)
                assert candidate.snapshot().terminal and candidate.worker.session_id not in registry._runs
            else:
                finish(registry, candidate)
        assert registry.active is None
        assert transport.call_count == len(db.audit.query(action="worker.record_usage")) == 1 + int(cap > .10)
        assert db.get_session(sid).total_cost_usd == (.20 if cap > .10 else .10)
        peer.clear_session_turns(sid)


@pytest.mark.parametrize("event", ["post", "recovery", "memory", "durable", "read"])
def test_change_during_setup_releases_slot_and_reset_guard(tmp_path, transport, event):
    path = tmp_path / "setup.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc:
        sid = svc.new_session("parent")
        registry = OperatorWorkerRegistry()
        candidate = prepare(db, svc, sid, .10)

        def setup():
            with registry.launch(candidate):
                assert registry.active is candidate
                if event == "post":
                    assert peer.record_worker_usage(sid, MEASURED)
                elif event == "memory":
                    memory_pending(peer, sid)
                elif event in ("recovery", "durable"):
                    induce_pending(peer, sid)
                    if event == "recovery":
                        peer.retry_worker_usage(sid)
                if event != "read":
                    assert peer.has_unpriced_worker_turns(sid) is (event in ("memory", "durable"))
                    assert peer.get_session(sid).total_cost_usd == (.10 if event in ("post", "recovery") else 0)

        fault = poll_fault(db, peer, "read") if event == "read" else nullcontext()
        try:
            # Exit the fault context normally so its independent witness
            # checks that SQLite actually denied a read after setup.
            with fault, pytest.raises(ValueError, match="spend"):
                setup()
        finally:
            if registry.active is not None:
                finish(registry, candidate)
        transport.assert_not_called()
        assert registry.active is None and candidate.worker.session_id not in registry._runs
        assert candidate.snapshot().terminal
        if event != "read":
            peer.clear_session_turns(sid)
        fresh = prepare(db, svc, sid, .10)
        with registry.launch(fresh):
            pass
        finish(registry, fresh)
        transport.assert_called_once()
        assert db.get_session(sid).total_cost_usd == .10


def close_at_completion(db, peer, svc, sid, call, n, mode, clear):
    run = prepare(db, svc, sid, .05 if n == 1 else .15, turns=n)
    queued = Event()
    emit = run.worker._emit

    def observe(kind, payload=None):
        emit(kind, payload)
        if kind == TURN_COMPLETED and payload["turn_number"] == n:
            queued.set()

    with patch.object(run.worker, "_emit", observe):
        if n == 2:
            pause_after_one(SimpleNamespace(call=call, peer=peer, sid=sid), run)
            run.resume("continue")
        else:
            run.worker.start()
        assert queued.wait(5) and call.call_count == n
        assert len(peer.audit.query(action="worker.record_usage")) == n - 1
        if mode in ("closed", "reopened"):
            db.close()
            with pytest.raises(PersistenceError):
                db.get_session(sid)
        if clear:
            with pytest.raises(PersistenceError, match="Worker"):
                peer.clear_session_turns(sid)
        if mode == "reopened":
            db.open()
        if mode == "denied":
            with poll_fault(db, peer, "read"):
                drain(run)
        else:
            drain(run)
    snapshot = run.snapshot()
    assert len(snapshot.responses) == n
    final = snapshot.responses[-1]
    assert (final.input_tokens, final.output_tokens, final.cost_usd) == (20_000, 0, .10)
    assert snapshot.can_export == final.usage_saved == (mode in ("normal", "reopened"))
    return run


@pytest.mark.parametrize("turns", [1, 2])
@pytest.mark.parametrize("clear", [False, True])
@pytest.mark.parametrize("mode", ["normal", "closed", "reopened", "denied"])
def test_queued_usage_survives_store_replacement(tmp_path, transport, turns, clear, mode):
    path = tmp_path / "close.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc:
        sid = svc.new_session("same")
        twin = db.new_session("same")
        run = close_at_completion(db, peer, svc, sid, transport, turns, mode, clear)
        pending = mode in ("closed", "denied")
        if pending:
            assert_blocked(peer, sid, cap=1.)
            assert not peer.load_turns(sid)
            assert "private result" not in str(peer._unsaved) and "private objective" not in str(peer._unsaved)
        peer.retry_worker_usage(sid)
        db.open()
        db.retry_worker_usage(sid)
        assert not db.has_unpriced_worker_turns(sid)
        assert not run.snapshot().can_retry
    with SqliteStore(path) as fresh:
        fresh.retry_worker_usage(sid)
        info = fresh.get_session(sid)
        assert (info.total_input_tokens, info.total_output_tokens, info.total_cost_usd) == (
            20_000 * turns, 0, .10 * turns,
        )
        assert fresh.get_session(twin).total_cost_usd == 0
        bills = fresh.audit.query(action="worker.record_usage", session_id=sid)
        assert len(bills) == transport.call_count == turns
        assert all(r["correlation_id"] == run.worker.session_id for r in bills)
        if pending:
            state, = [json.loads(r["after_state"]) for r in bills if r["target_id"] == str(turns)]
            assert state["complete"] is False and state["source_sha256"] is None
            assert not fresh.load_turns(sid)
        fresh.clear_session_turns(sid)


def dropped_run(path, call, reset):
    with SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc:
        sid, twin = svc.new_session("same"), db.new_session("same")
        run = close_at_completion(db, peer, svc, sid, call, 1, "closed", False)
        owner = run.plan.bind(run.worker)
        if reset:
            peer.clear_session_turns(sid)
        return owner, twin, [weakref.ref(obj) for obj in (run, svc, db, peer)]


@pytest.mark.parametrize("reset", [False, True])
@pytest.mark.parametrize("other", [False, True])
def test_closed_owner_never_yields_execution_identity(tmp_path, transport, reset, other):
    path = tmp_path / "retire.db"
    owner, twin, refs = dropped_run(path, transport, reset)
    gc.collect()
    assert all(ref() is None for ref in refs)
    sid = owner.parent_id
    substitute = replace(owner, parent_id=twin if other else sid, chunk_id="different", objective="replacement")
    with SqliteStore(path) as db:
        reject_replacement(db, substitute)
        # Reusing every original identity field with a different response
        # must not let the replacement caller claim the pending charge.
        reject_replacement(db, owner)
        with pytest.raises(PersistenceError):
            db.bind_worker_execution(substitute)
        db.retry_worker_usage(sid)
        db.retry_worker_usage(sid)
        assert db.get_session(sid).total_cost_usd == (0 if reset else .10)
        assert db.get_session(twin).total_cost_usd == 0
        assert not db.load_turns(sid) and not db.load_turns(twin)
        assert not db.audit.query(action="worker.merge") and not db.audit.query(action="worker.export")
        assert len(db.audit.query(action="worker.retire")) == int(reset)
        transport.assert_called_once()


@pytest.mark.parametrize("cap", [.10, .15])
def test_headless_bound_start_also_rechecks_settlement(tmp_path, transport, cap):
    path = tmp_path / "direct.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc:
        sid = svc.new_session("parent")
        candidate = prepare(db, svc, sid, cap)
        assert peer.record_worker_usage(sid, MEASURED)
        assert db.get_session(sid).total_cost_usd == .10
        try:
            if cap == .10:
                with pytest.raises(ValueError, match="spend"):
                    candidate.worker.start()
                transport.assert_not_called()
            else:
                candidate.worker.start()
        finally:
            if candidate.worker._thread is not None:
                drain(candidate)
        assert candidate.snapshot().terminal
        assert transport.call_count == int(cap > .10)
        assert peer.get_session(sid).total_cost_usd == (.20 if cap > .10 else .10)
        peer.clear_session_turns(sid)


@pytest.mark.parametrize("route", ["Send", "Step", "Auto"])
@pytest.mark.parametrize("cap", [.10, .15])
def test_draft_commit_cannot_carry_an_old_spending_decision(tmp_path, transport, route, cap):
    from tests.test_auto_hold import request_once
    from tests.test_r4_budget import PAID, QApplication

    app = QApplication.instance() or QApplication([])
    path = tmp_path / "draft.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        sid = db.new_session("parent")
        method = "commit_auto_draft" if route == "Auto" else "add_user_turn"
        save = getattr(ConversationService, method)
        settled = []

        def post(service, *args):
            result = save(service, *args)
            settled.append(peer.record_worker_usage(sid, MEASURED))
            return result

        with patch.object(ConversationService, method, post):
            request_once(db, sid, app, route, replace(PAID, max_spend_usd=cap))
        assert settled == [True]
        assert transport.call_count == int(cap > .10)
        assert db.get_session(sid).total_cost_usd == (.20 if cap > .10 else .10)
        peer.clear_session_turns(sid)
