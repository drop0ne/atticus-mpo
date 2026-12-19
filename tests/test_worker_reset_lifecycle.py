"""A live Worker owns its parent's spending period until final reconciliation."""
from __future__ import annotations

import gc
import time
from contextlib import closing
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core.errors import PersistenceError
from core.events import TURN_COMPLETED
from persistence.sqlite_store import SqliteStore, TurnUsageReceipt
from services.conversation_service import ConversationService
from services.operator_worker_registry import OperatorWorkerRegistry
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun
from tests.test_worker_measurements import CLOUD, drain
from tests.test_worker_read_recovery import poll_fault

CONFIG = replace(CLOUD, max_spend_usd=.15, max_bridge_turns=2)
PEER_BILL = TurnUsageReceipt("other-run", 1, "openai", "gpt-4o", 20_000, 0, .10, False)


@pytest.fixture
def parent(tmp_path):
    path = tmp_path / "shared.db"
    with (SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc,
          patch("providers.openai_provider.OpenAI") as sdk):
        call = sdk.return_value.chat.completions.create
        call.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="fixture"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=20_000, completion_tokens=0),
        )
        sid = svc.new_session("same")
        svc.add_user_turn("keep until reset")
        yield SimpleNamespace(db=db, peer=peer, svc=svc, sid=sid, call=call, path=path)


def build(p, *, turns=2):
    plan = plan_worker(CONFIG, p.db.get_session(p.sid), (), "fixture", turn_limit=turns)
    return WorkerRun(plan, plan.build_worker(), p.svc, p.db)


def pause_after_one(p, run):
    run.worker.start()
    deadline = time.monotonic() + 5
    while not run.snapshot().can_resume and time.monotonic() < deadline:
        run.poll()
        time.sleep(.002)
    assert run.snapshot().can_resume
    assert p.call.call_count == 1 and p.peer.get_session(p.sid).total_cost_usd == .10


def assert_abandoned(worker, call):
    deadline = time.monotonic() + 5
    while worker.get_result() is None and time.monotonic() < deadline:
        time.sleep(.002)
    assert worker.get_result() is not None
    call.assert_not_called()


def attempt_reset(p, method):
    try:
        if method == "service":
            p.svc.clear_transcript()
        else:
            p.peer.clear_session_turns(p.sid)
    except PersistenceError as exc:
        return str(exc)
    finally:
        if method == "reopen":
            p.db.close()
            p.db.open()
    return ""


@pytest.mark.parametrize("method", ["service", "peer", "reopen"])
@pytest.mark.parametrize("phase", ["created", "paused", "inflight", "awaiting-poll"])
def test_accepted_execution_keeps_its_period_through_second_receipt(parent, method, phase):
    p = parent
    run = build(p)
    entered, release, queued = Event(), Event(), Event()
    emit = run.worker._emit

    def notify(event, payload=None):
        emit(event, payload)
        if event == TURN_COMPLETED and payload["turn_number"] == 2:
            queued.set()

    def reply(**kwargs):
        if p.call.call_count == 2:
            entered.set()
            assert release.wait(5)
        return p.call.return_value

    p.call.side_effect = reply
    with patch.object(run.worker, "_emit", notify):
        if phase == "created":
            reason = attempt_reset(p, method)
        pause_after_one(p, run)
        if phase == "paused":
            reason = attempt_reset(p, method)
        run.resume("next")
        try:
            assert entered.wait(5)
            if phase == "inflight":
                reason = attempt_reset(p, method)
        finally:
            release.set()
        assert queued.wait(5)
        if phase == "awaiting-poll":
            reason = attempt_reset(p, method)
        drain(run)
    p.peer.retry_worker_usage(p.sid)
    p.db.retry_worker_usage(p.sid)
    assert reason and "worker" in reason.lower()
    assert not p.db.audit.query(action="session.clear_turns")
    assert p.call.call_count == 2
    assert [(r.cost_usd, r.usage_saved) for r in run.snapshot().responses] == [(.10, True)] * 2
    with SqliteStore(p.path) as fresh:
        assert len(fresh.audit.query(action="worker.record_usage")) == 2
        assert fresh.get_session(p.sid).total_cost_usd == .20
        assert fresh.get_session(p.sid).total_input_tokens == 40_000
        assert not fresh.has_unpriced_worker_turns(p.sid)
        assert fresh.load_turns(p.sid)[0].text == "keep until reset"
        fresh.clear_session_turns(p.sid)
        assert fresh.get_session(p.sid).total_cost_usd == 0


def test_other_parent_and_file_remain_independent_and_peer_settlement_still_blocks(parent, tmp_path):
    p = parent
    twin = p.db.new_session("same")
    run = build(p)
    pause_after_one(p, run)
    try:
        p.peer.clear_session_turns(twin)
        with SqliteStore(tmp_path / "other.db") as separate:
            # The two databases have the very same parent ID.
            sid = separate.new_session("same")
            with separate._db as db:
                db.execute("UPDATE sessions SET id=? WHERE id=?", (p.sid, sid))
            separate.clear_session_turns(p.sid)
        assert p.peer.record_worker_usage(p.sid, PEER_BILL)
        with pytest.raises(ValueError, match="spend"):
            run.resume("over limit")
        assert not run.snapshot().instructions
    finally:
        run.discard()
        drain(run)
    assert p.call.call_count == 1
    assert p.db.get_session(p.sid).total_cost_usd == .20
    p.svc.clear_transcript()


@pytest.mark.parametrize("ending", ["finish", "discard", "staged", "pending"])
def test_terminal_cleanup_preserves_retirement_and_allows_fresh_start(parent, ending):
    p = parent
    run = build(p)
    if ending == "pending":
        run.worker.start()
        with poll_fault(p.db, p.peer, "read"):
            drain(run)
        assert p.peer.has_unpriced_worker_turns(p.sid)
    else:
        pause_after_one(p, run)
        if ending == "staged":
            p.db._db.execute("""CREATE TEMP TRIGGER deny BEFORE INSERT ON turns
                                BEGIN SELECT RAISE(IGNORE); END""")
        if ending == "discard":
            run.discard()
        else:
            run.finish()
        drain(run)
        if ending == "staged":
            assert run.snapshot().can_retry
            p.db._db.execute("DROP TRIGGER deny")
    p.svc.clear_transcript()
    if ending == "finish":
        with pytest.raises(PersistenceError):
            run.export()
    if ending == "staged":
        run.retry_handoff()
        assert run.snapshot().can_retry
    with pytest.raises(ValueError):
        run.resume("retired")
    p.peer.retry_worker_usage(p.sid)
    p.db.retry_worker_usage(p.sid)
    assert not p.peer.has_unpriced_worker_turns(p.sid)
    assert not p.peer.load_turns(p.sid)
    assert p.db.get_session(p.sid).total_cost_usd == 0
    fresh = build(p, turns=1)
    fresh.worker.start()
    drain(fresh)
    assert p.call.call_count == 2
    assert p.db.get_session(p.sid).total_cost_usd == .10
    assert fresh.snapshot().can_export


@pytest.mark.parametrize("failure", ["setup", "start", "discard"])
def test_abandoned_launch_cannot_dispatch_after_clear(parent, failure):
    p = parent
    run = build(p, turns=1)
    registry = OperatorWorkerRegistry()
    if failure == "discard":
        run.discard()
    else:
        with (patch.object(run.worker, "start", side_effect=RuntimeError("startup")),
              pytest.raises(RuntimeError), registry.launch(run)):
            if failure == "setup":
                raise RuntimeError("setup")
    assert registry.active is None
    p.peer.clear_session_turns(p.sid)
    # Even a retained session object cannot send the abandoned plan.
    run.worker.start()
    drain(run)
    assert_abandoned(run.worker, p.call)
    assert not p.db.load_turns(p.sid)
    assert p.db.get_session(p.sid).total_cost_usd == 0


def test_failed_admission_leaves_no_reset_block(parent):
    p = parent
    plan = plan_worker(CONFIG, p.db.get_session(p.sid), (), "next")
    assert p.peer.record_worker_usage(p.sid, replace(PEER_BILL, cost_usd=.15))
    with pytest.raises(ValueError, match="spend"):
        WorkerRun(plan, plan.build_worker(), p.svc, p.db)
    p.peer.clear_session_turns(p.sid)
    p.call.assert_not_called()


@pytest.mark.parametrize("reopen", [False, True])
def test_plan_frozen_before_reset_must_not_send_old_history(tmp_path, reopen):
    path = tmp_path / "frozen.db"
    with SqliteStore(path) as db, closing(ConversationService(db)) as svc:
        sid = svc.new_session("parent")
        old = svc.add_user_turn("obsolete context")
        plan = plan_worker(CONFIG, db.get_session(sid), (old,), "fixture",
                           include_parent_history=True, turn_limit=1)
        svc.clear_transcript()
    if reopen:
        del db, svc
        gc.collect()
    with (SqliteStore(path) as current, closing(ConversationService(current)) as active,
          patch("providers.openai_provider.OpenAI") as sdk):
        call = sdk.return_value.chat.completions.create
        call.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="fixture"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=20_000, completion_tokens=0),
        )
        active.load_session(sid)
        first = active.add_user_turn("current context")
        active.add_user_turn("outside selection")
        last = active.add_user_turn("more context")
        worker = plan.build_worker()
        with pytest.raises(PersistenceError, match="context"):
            stale = WorkerRun(plan, worker, active, current)
            stale.worker.start()
            drain(stale)
        worker.start()
        assert_abandoned(worker, call)
        new = plan_worker(CONFIG, current.get_session(sid), (first, last), "fixture",
                          include_parent_history=True, turn_limit=1)
        run = WorkerRun(new, new.build_worker(), active, current)
        run.worker.start()
        drain(run)
        call.assert_called_once()
        messages = str(call.call_args.kwargs["messages"])
        assert first.text in messages and last.text in messages
        assert old.text not in messages and "outside selection" not in messages
