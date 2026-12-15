"""A corrupt historical Worker charge must never open a finite paid dispatch path."""
from __future__ import annotations

import json
import os
import time
from contextlib import ExitStack
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication

from core.types import ProgramSettings, ProviderName, SecretStr
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun
from ui.qt_turns import ManualTurns

PAID = ProgramSettings(enabled_providers=("openai",), starter_provider=ProviderName.OPENAI,
                       openai_model="gpt-4o", openai_key=SecretStr("fixture"), stream=False,
                       max_spend_usd=1.0, max_bridge_turns=1)
LOCAL = ProgramSettings(enabled_providers=("ollama",), starter_provider=ProviderName.OLLAMA,
                        ollama_model="fixture:latest", stream=False, max_spend_usd=1.0, max_bridge_turns=1)
PRIOR = "SELECT after_state FROM audit_log WHERE correlation_id='prior' AND action='worker.record_usage'"


def historical_state(db, fault):
    raw = db._db.execute(PRIOR).fetchone()[0]
    state = json.loads(raw)
    if fault == "missing":
        del state["cost_usd"]
    elif fault == "malformed":
        return '{"cost_usd":'
    elif fault == "non-object":
        return '[]'
    elif fault == "infinite":
        return json.dumps(dict(state, cost_usd="overflow")).replace('"overflow"', '1e999')
    elif fault == "negative-tokens":
        state["input_tokens"] = -1
    elif fault == "boolean-tokens":
        state["output_tokens"] = False
    elif fault == "overflow-tokens":
        state["output_tokens"] = 2**63
    elif fault not in ("valid", "local-charge"):
        state["cost_usd"] = {
            "unknown": None, "text": "0.25", "negative": -0.25, "boolean": True,
            "nan": float("nan"),
        }[fault]
    return json.dumps(state)


def drain(run, paused=False):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        run.poll()
        snap = run.snapshot()
        if (paused and snap.can_resume) or (not paused and snap.terminal):
            return
        time.sleep(.002)
    pytest.fail("Worker did not reach its expected boundary")


@pytest.mark.parametrize("mode", ["Send", "Step", "Auto", "Worker", "Resume"])
@pytest.mark.parametrize(("fault", "config", "allowed"), [
    *(pytest.param(f, PAID, False, id=f) for f in (
        "missing", "unknown", "text", "negative", "boolean", "infinite", "nan",
        "malformed", "non-object", "negative-tokens", "boolean-tokens", "overflow-tokens",
    )),
    pytest.param("valid", PAID, True, id="valid-paid"),
    pytest.param("local-charge", PAID, True, id="zero-local-charge"),
    pytest.param("text", LOCAL, True, id="local"),
    pytest.param("malformed", LOCAL, True, id="local-damaged-history"),
    pytest.param("malformed", replace(PAID, max_spend_usd=None), True, id="unlimited"),
])
def test_historical_charge_is_checked_before_dispatch(tmp_path, mode, fault, config, allowed):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "charges.db"
    with (ExitStack() as stores, patch("providers.openai_provider.OpenAI") as sdk,
          patch("providers.ollama_provider.httpx.post") as local):
        db = stores.enter_context(SqliteStore(path))
        cloud = sdk.return_value.chat.completions.create
        cloud.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=5, completion_tokens=3),
        )
        local.return_value.json.return_value = {
            "done": True, "done_reason": "stop", "message": {"content": "ok"},
            "prompt_eval_count": 5, "eval_count": 3,
        }
        svc = ConversationService(db)
        sid = svc.new_session("parent")
        if fault == "local-charge":
            svc.record_worker_usage(sid, run_id="prior", turn_number=1, provider=ProviderName.OLLAMA,
                                    model_id=LOCAL.ollama_model, input_tokens=None, output_tokens=None,
                                    cost_usd=0.0, complete=False)
        else:
            svc.record_worker_usage(sid, run_id="prior", turn_number=1, provider=ProviderName.OPENAI,
                                    model_id="gpt-4o", input_tokens=5, output_tokens=3,
                                    cost_usd=0.25, complete=False)
        ctl = ManualTurns(svc, TranscriptManager(svc), db)
        run = None
        error = ""
        try:
            if mode == "Resume":
                # Introduce the fault after a good first turn, while the run is paused.
                plan = plan_worker(config, db.get_session(sid), (), "fixture", turn_limit=2)
                run = WorkerRun(plan, plan.build_worker(), svc, db)
                run.worker.start()
                drain(run, paused=True)
                assert local.call_count + cloud.call_count == 1
                local.reset_mock()
                cloud.reset_mock()
            raw = historical_state(db, fault)
            with db._db:
                db._db.execute("UPDATE audit_log SET after_state=? WHERE correlation_id='prior'", (raw,))
            if mode != "Resume":
                # No in-memory state may mask damaged evidence from a prior run.
                ctl.close()
                svc.close()
                stores.close()
                db = stores.enter_context(SqliteStore(path))
                svc = ConversationService(db)
                svc.load_session(sid)
                ctl = ManualTurns(svc, TranscriptManager(svc), db)
                assert db._db.execute(PRIOR).fetchone()[0] == raw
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
                assert run.snapshot().can_export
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
            assert db._db.execute(PRIOR).fetchone()[0] == raw
        finally:
            if run and not run.snapshot().terminal:
                run.discard()
                drain(run)
            ctl.close()
            svc.close()
