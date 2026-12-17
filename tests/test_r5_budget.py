"""A lower stored total cannot reopen a finite paid route. No real provider traffic."""
from __future__ import annotations

import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core.types import ProviderName
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun
from tests.test_r4_accounting import MEASURED, induce_pending
from tests.test_r4_budget import LOCAL, PAID, ManualTurns, QApplication, drain


def set_cost(db, sid, cost):
    s = db.get_session(sid)
    db.update_session_usage(sid, total_tokens=s.total_tokens, total_output_tokens=s.total_output_tokens,
                            total_input_tokens=s.total_input_tokens, total_cost_usd=cost)


@pytest.mark.parametrize("mode", ["Send", "Step", "Auto", "Worker", "Resume"])
@pytest.mark.parametrize(("config", "balance", "allowed"), [
    pytest.param(replace(PAID, max_spend_usd=.05), 0., False, id="contradiction"),
    pytest.param(replace(PAID, max_spend_usd=.05), .10, False, id="at-cap-or-above"),
    pytest.param(replace(PAID, max_spend_usd=None), 0., True, id="unlimited"),
    pytest.param(replace(LOCAL, max_spend_usd=.05), 0., True, id="local"),
    pytest.param(PAID, .15, True, id="other-legitimate-cost"),
])
def test_receipt_floor_before_transport(tmp_path, mode, config, balance, allowed):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "spent.db"
    with (SqliteStore(path) as db, patch("providers.openai_provider.OpenAI") as sdk,
          patch("providers.ollama_provider.httpx.post") as local):
        cloud = sdk.return_value.chat.completions.create
        cloud.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=5, completion_tokens=3))
        local.return_value.json.return_value = {
            "done": True, "done_reason": "stop", "message": {"content": "ok"},
            "prompt_eval_count": 5, "eval_count": 3,
        }
        sid = db.new_session("parent")
        svc = ConversationService(db)
        svc.load_session(sid)
        run = None
        if mode == "Resume":
            plan = plan_worker(config, db.get_session(sid), (), "fixture", turn_limit=2)
            run = WorkerRun(plan, plan.build_worker(), svc, db)
            run.worker.start()
            drain(run, paused=True)
            assert local.call_count + cloud.call_count == 1
            local.reset_mock()
            cloud.reset_mock()
        db.record_worker_usage(sid, MEASURED)
        set_cost(db, sid, balance)
        if mode != "Resume":
            svc.close()
            db.close()
            db.open()
            svc = ConversationService(db)
            svc.load_session(sid)
            assert (db.get_session(sid).total_input_tokens, db.get_session(sid).total_output_tokens) == (5, 3)
        ctl = ManualTurns(svc, TranscriptManager(svc), db)
        error = ""
        try:
            try:
                if mode == "Send":
                    ctl.send(config.starter_provider, config, "draft")
                elif mode == "Step":
                    ctl.bridge_step(config, "draft")
                elif mode == "Auto":
                    ctl.bridge_auto(config, "draft")
                elif mode == "Worker":
                    plan = plan_worker(config, db.get_session(sid), (), "fixture",
                                       has_unpriced_turns=config.max_spend_usd is not None
                                       and db.has_unpriced_auto_turns(sid))
                    run = WorkerRun(plan, plan.build_worker(), svc, db)
                    run.worker.start()
                else:
                    run.resume("continue")
            except ValueError as exc:
                error = str(exc)
            if run and not error:
                drain(run)
            deadline = time.monotonic() + 5
            while ctl.busy and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.002)
            assert not ctl.busy
            assert cloud.call_count == int(allowed and config.starter_provider == ProviderName.OPENAI)
            assert local.call_count == int(allowed and config.starter_provider == ProviderName.OLLAMA)
            if allowed:
                assert not error
            else:
                assert "spend" in error.lower()
                assert not db.load_turns(sid)
                assert db.get_session(sid).total_cost_usd == balance
        finally:
            if run and not run.snapshot().terminal:
                run.discard()
                drain(run)
            ctl.close()
            svc.close()


@pytest.mark.parametrize("kind", ["worker", "auto", "mixed"])
@pytest.mark.parametrize(("total", "blocked"), [(0.30, False), (0.40, False), (0.299, True)])
def test_floor_sums_each_confirmed_charge_once(tmp_path, kind, total, blocked):
    with SqliteStore(tmp_path / "sum.db") as db:
        sid = db.new_session("same")
        if kind == "auto":
            db.append_auto_response(sid, None, MEASURED)
        else:
            induce_pending(db, sid)
            db.retry_worker_usage(sid)
            db.retry_worker_usage(sid)
        other = replace(MEASURED, run_id="second", cost_usd=.20)
        if kind == "worker":
            db.record_worker_usage(sid, other)
        else:
            db.append_auto_response(sid, None, other)
        set_cost(db, sid, total)
        assert db.has_unpriced_worker_turns(sid) is blocked
        assert db.has_unpriced_auto_turns(sid) is blocked
        assert db.get_session(sid).total_cost_usd == total


def test_reset_excludes_prior_charges_but_small_new_charges_still_count(tmp_path):
    with SqliteStore(tmp_path / "reset.db") as db:
        sid = db.new_session("parent")
        db.record_worker_usage(sid, MEASURED)
        db.clear_session_turns(sid)
        assert not db.has_unpriced_auto_turns(sid)
        db.record_worker_usage(sid, replace(MEASURED, run_id="after", cost_usd=1e-12))
        assert not db.has_unpriced_worker_turns(sid)
        set_cost(db, sid, 0.0)
        assert db.has_unpriced_worker_turns(sid)
