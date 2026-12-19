"""A known Auto discrepancy must survive new usage, controllers, and stores."""
from __future__ import annotations

from contextlib import closing
from dataclasses import replace
from unittest.mock import patch

import pytest

from core.errors import PersistenceError
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun
from tests.test_auto_hold import request_once
from tests.test_auto_spending import deny_reads, paid_response
from tests.test_qt_auto_turns import wait_until_idle
from tests.test_r4_budget import LOCAL, PAID, ManualTurns, QApplication, drain

UNLIMITED = replace(PAID, max_spend_usd=None)
ROUTES = ("Send", "Step", "Auto", "Worker")


@pytest.fixture
def billing(tmp_path):
    app = QApplication.instance() or QApplication([])
    with patch("providers.openai_provider.OpenAI") as sdk:
        request = sdk.return_value.chat.completions.create
        request.return_value = paid_response()
        yield tmp_path / "continuity.db", app, request


def interrupt_evidence(path, app, request, fault, sid=None):
    """Intervene after a real commit and before the active run checks the save."""
    with (SqliteStore(path) as owner, SqliteStore(path) as peer, closing(ConversationService(owner)) as svc,
          closing(ManualTurns(svc, TranscriptManager(svc), owner)) as ctl):
        prior = request.call_count
        if sid is None:
            sid = svc.new_session("same")
        else:
            svc.load_session(sid)
        changes = []
        save = svc.commit_auto_response

        def alter(*args, **kwargs):
            result = save(*args, **kwargs)
            if kwargs["turn_number"] == 2:
                assert peer.get_session(sid).total_cost_usd == (.30 if prior else .20)
                if fault == "read":
                    def deny(*args):
                        refusal = deny_reads("audit_log")(*args)
                        if refusal:
                            changes.append("read")
                        return refusal

                    owner._db.set_authorizer(deny)
                else:
                    with peer._db as db:
                        if fault != "total":
                            target = kwargs["run_id"] + (":1" if fault == "first" else ":2")
                            deleted = db.execute(
                                "DELETE FROM audit_log WHERE session_id=? AND target_id=? AND "
                                "(action='bridge_auto.commitment' OR (action='bridge_auto.record_turn' AND ?))",
                                (sid, target, fault != "confirmation"),
                            )
                            assert deleted.rowcount == (1 if fault == "confirmation" else 2)
                        assert db.execute("UPDATE sessions SET total_cost_usd=? WHERE id=?",
                                          (.20 if prior else .10, sid)).rowcount == 1
                    changes.append(fault)
            return result

        ctl.bridge_auto(replace(PAID, max_bridge_turns=3), "start")
        worker = ctl._worker
        with (patch.object(svc, "commit_auto_response", side_effect=alter) as commits,
              patch.object(worker, "acknowledge_turn", wraps=worker.acknowledge_turn) as ack):
            wait_until_idle(app, ctl)
        owner._db.set_authorizer(None)
        assert changes and set(changes) == {fault}
        assert request.call_count - prior == commits.call_count == ack.call_count == 2
        assert [call.args[1] for call in ack.call_args_list] == [1, 2]
        assert all(call.kwargs["saved"] for call in ack.call_args_list)
        assert "spend" in ack.call_args.kwargs["stop_reason"].lower()
        assert [turn.cost_usd for turn in peer.load_turns(sid)] == [0, .10, .10]
        return sid


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("between", ["Send", "Step", None])
def test_new_request_cannot_forget_active_auto_discrepancy(billing, route, between):
    path, app, request = billing
    sid = interrupt_evidence(path, app, request, "total" if between else "last")
    if between:
        with SqliteStore(path) as later:
            assert later.verified_spend(sid) is None
            request_once(later, sid, app, between, UNLIMITED)
            assert request.call_count == 3
    with SqliteStore(path) as fresh:
        info = fresh.get_session(sid)
        assert info.total_cost_usd == (.20 if between else .10)
        assert info.total_input_tokens == (60_000 if between else 40_000)
        before = fresh.load_turns(sid)
        with pytest.raises(ValueError, match="spend"):
            request_once(fresh, sid, app, route, replace(PAID, max_spend_usd=.25 if between else .15))
        assert request.call_count == (3 if between else 2)
        assert fresh.verified_spend(sid) is None and fresh.load_turns(sid) == before


@pytest.mark.parametrize("fault", ["last", "total"])
def test_paused_worker_rechecks_auto_discrepancy_after_an_unlimited_charge(billing, fault):
    path, app, request = billing
    with SqliteStore(path) as owner, closing(ConversationService(owner)) as svc:
        sid = svc.new_session("same")
        config = replace(PAID, max_spend_usd=.35, max_bridge_turns=2)
        plan = plan_worker(config, owner.get_session(sid), (), "first")
        run = WorkerRun(plan, plan.build_worker(), svc, owner)
        run.worker.start()
        try:
            drain(run, paused=True)
            request.assert_called_once()
            interrupt_evidence(path, app, request, fault, sid)
            with SqliteStore(path) as later:
                request_once(later, sid, app, "Send", UNLIMITED)
            info = owner.get_session(sid)
            assert (info.total_cost_usd, info.total_input_tokens) == (.30, 80_000)
            with pytest.raises(ValueError, match="spend"):
                run.resume("continue")
            assert run.snapshot().can_resume and not run.snapshot().instructions
            assert request.call_count == 4
        finally:
            run.discard()
            drain(run)


@pytest.mark.parametrize("fault", ["first", "last", "confirmation", "total"])
def test_only_affected_period_is_held_across_mixed_usage_and_failed_reset(billing, fault):
    path, app, request = billing
    sid = interrupt_evidence(path, app, request, fault)
    with SqliteStore(path) as later, patch("providers.ollama_provider.httpx.post") as local:
        other = later.new_session("same")
        request_once(later, other, app, "Send", PAID)
        local.return_value.json.return_value = {
            "done": True, "done_reason": "stop", "message": {"content": "local"},
            "prompt_eval_count": 5, "eval_count": 0,
        }
        request_once(later, sid, app, "Auto", LOCAL)
        local.assert_called_once()
        for kind in ROUTES:
            request_once(later, sid, app, kind, UNLIMITED)
        assert request.call_count == 7 and later.get_session(sid).total_cost_usd == .50
        later._db.execute("""CREATE TEMP TRIGGER refuse BEFORE INSERT ON audit_log
                            WHEN NEW.action='session.clear_turns' BEGIN SELECT RAISE(ABORT,'test'); END""")
        with pytest.raises(PersistenceError):
            later.clear_session_turns(sid)
    with SqliteStore(path) as fresh:
        with pytest.raises(ValueError, match="spend"):
            request_once(fresh, sid, app, "Send", PAID)
        assert request.call_count == 7
        fresh.clear_session_turns(sid)
        request_once(fresh, sid, app, "Send", PAID)
        assert request.call_count == 8 and fresh.get_session(sid).total_cost_usd == .10
        assert fresh.get_session(other).total_cost_usd == .10


@pytest.mark.parametrize("fault", ["total", "read", "last"])
@pytest.mark.parametrize("additional", [False, True])
def test_balance_restoration_requires_complete_evidence(billing, fault, additional):
    path, app, request = billing
    sid = interrupt_evidence(path, app, request, fault)
    with SqliteStore(path) as later:
        if additional:
            request_once(later, sid, app, "Send", UNLIMITED)
        if fault != "read":
            with later._db as db:
                db.execute("UPDATE sessions SET total_cost_usd=? WHERE id=?", (.30 if additional else .20, sid))
    with SqliteStore(path) as fresh:
        if fault == "last":
            with pytest.raises(ValueError, match="spend"):
                request_once(fresh, sid, app, "Auto", PAID)
            assert request.call_count == 2 + additional
        else:
            # Identical response content, committed by separate dispatches.
            request_once(fresh, sid, app, "Auto", PAID)
            assert request.call_count == 3 + additional
            assert fresh.get_session(sid).total_cost_usd == (.40 if additional else .30)


def speech_callback(db, sid):
    """Use the real Tk billing callback with no display or audio transport."""
    from types import SimpleNamespace

    pytest.importorskip("tkinter")
    from services.cost_service import CostService
    from services.tts_service import TTSSpendEstimate
    from services.viewmodel import WorkbenchViewModel
    from ui.app import DualLLMWorkbench

    window = object.__new__(DualLLMWorkbench)
    window._store = db
    window._svc = SimpleNamespace(session_id=sid)
    window._vm = WorkbenchViewModel(config=PAID)
    window._vm.on_session_loaded(db.get_session(sid), db.load_turns(sid))
    window._cost_service = CostService()
    window._restore_cost_state()
    window._refresh_cost_dashboard = lambda: None
    window._set_status = lambda _: None
    return lambda: window._apply_tts_spend_estimate(TTSSpendEstimate(input_tokens_est=100, cost_usd_est=.10))


@pytest.mark.parametrize("fault", ["total", "read"])
def test_speech_charge_cannot_mask_auto_deficit(billing, fault):
    path, app, request = billing
    sid = interrupt_evidence(path, app, request, fault)
    with SqliteStore(path) as later:
        speech_callback(later, sid)()
    with SqliteStore(path) as fresh:
        info = fresh.get_session(sid)
        assert (info.total_tts_cost_usd, info.total_tts_input_tokens) == (.10, 100)
        assert info.total_input_tokens == 40_000
        if fault == "total":
            assert info.total_cost_usd == .20
            with pytest.raises(ValueError, match="spend"):
                request_once(fresh, sid, app, "Send", replace(PAID, max_spend_usd=.25))
            assert request.call_count == 2
        else:
            assert info.total_cost_usd == pytest.approx(.30)
            request_once(fresh, sid, app, "Send", replace(PAID, max_spend_usd=.31))
            assert request.call_count == 3


@pytest.mark.parametrize("stale", [True, False])
def test_speech_estimate_keeps_peer_worker_settlement(tmp_path, stale):
    from tests.test_ordinary_settlement import BILL

    path = tmp_path / "speech.db"
    with SqliteStore(path) as db, SqliteStore(path) as peer:
        sid = db.new_session("same")
        if not stale:
            assert peer.record_worker_usage(sid, BILL)
        report = speech_callback(db, sid)
        if stale:
            assert peer.record_worker_usage(sid, BILL)
        assert db.get_session(sid).total_input_tokens == 20_000
        report()
    with SqliteStore(path) as fresh:
        info = fresh.get_session(sid)
        assert (info.total_cost_usd, info.total_input_tokens) == (.20, 20_000)
        assert (info.total_tts_cost_usd, info.total_tts_input_tokens) == (.10, 100)
        assert float(fresh.verified_spend(sid)) == .20
        assert len(fresh.audit.query(action="worker.record_usage")) == 1
