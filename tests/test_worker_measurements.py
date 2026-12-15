"""Worker charge preservation and downstream spending gates with offline transports."""
from __future__ import annotations

import json
import os
import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core.types import ProgramSettings, ProviderName, SecretStr
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun

LOCAL = ProgramSettings(enabled_providers=("ollama",), starter_provider=ProviderName.OLLAMA,
                        ollama_model="fixture:latest", stream=False, max_bridge_turns=1)
CLOUD = ProgramSettings(enabled_providers=("openai",), starter_provider=ProviderName.OPENAI,
                        openai_model="gpt-4o", openai_key=SecretStr("fixture"), stream=False,
                        max_bridge_turns=1)


def drain(run):
    deadline = time.monotonic() + 5
    while not run.snapshot().terminal and time.monotonic() < deadline:
        run.poll()
        time.sleep(.002)
    assert run.snapshot().terminal
    run.poll()


@pytest.mark.parametrize(("terminal", "stream", "inputs", "outputs"), [
    ({"message": {"content": None}}, False, 5, 3),
    ({"message": {"content": ["invalid"]}}, False, 5, 3),
    ({"message": None}, False, 5, 3),
    ({"message": {"content": chr(0xD800)}}, False, 5, 3),
    ({"message": {"content": ""}}, False, 5, 3),
    ({"message": {"content": "partial"}, "done_reason": "length"}, False, 5, 3),
    ({"message": {"content": None}}, True, 5, 3),
    ({"message": {"content": {"invalid": True}}}, True, 5, 3),
    ({"message": {"content": "partial"}, "done_reason": "length"}, True, 5, 3),
    ({"message": {"content": None}}, False, 0, None),
    ({"message": {"content": None}}, False, None, 0),
])
def test_invalid_terminal_keeps_measured_usage_once(tmp_path, terminal, stream, inputs, outputs):
    path = tmp_path / "measurement.db"
    response = {"done": True, "done_reason": "stop", **terminal}
    if inputs is not None:
        response["prompt_eval_count"] = inputs
    if outputs is not None:
        response["eval_count"] = outputs
    with (SqliteStore(path) as store, patch("providers.ollama_provider.httpx.post") as post,
          patch("providers.ollama_provider.httpx.stream") as http):
        post.return_value.json.return_value = response
        http.return_value.__enter__.return_value.iter_lines.return_value = [
            json.dumps({"message": {"content": "preview"}, "done": False}), json.dumps(response),
        ]
        service = ConversationService(store)
        sid = service.new_session("local")
        plan = plan_worker(replace(LOCAL, stream=stream), store.get_session(sid), (), "fixture")
        run = WorkerRun(plan, plan.build_worker(), service, store)
        run.worker.start()
        drain(run)
        assert post.call_count + http.call_count == 1
        assert run.snapshot().state == "FAILED" and not run.snapshot().can_export
        assert not store.load_turns(sid)
        service.close()
    with SqliteStore(path) as db:
        receipts = db.audit.query(action="worker.record_usage", session_id=sid)
        assert len(receipts) == 1
        usage = json.loads(receipts[0]["after_state"])
        assert (usage["input_tokens"], usage["output_tokens"]) == (inputs, outputs)
        assert usage["cost_usd"] == 0.0 and not usage["complete"]
        session = db.get_session(sid)
        assert (session.total_input_tokens, session.total_output_tokens) == (inputs or 0, outputs or 0)


@pytest.mark.parametrize("mode", ["Send", "Step", "Auto", "Worker"])
@pytest.mark.parametrize(("base", "limit", "allowed"), [
    (CLOUD, 1.0, False), (CLOUD, None, True), (LOCAL, 1.0, True),
], ids=["priced", "unlimited", "local"])
def test_unpriced_worker_receipt_controls_next_request(tmp_path, mode, base, limit, allowed):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app_type = pytest.importorskip("PySide6.QtWidgets").QApplication
    from ui.qt_turns import ManualTurns

    app = app_type.instance() or app_type([])
    cfg = replace(base, max_spend_usd=limit)
    path = tmp_path / "spend.db"
    with SqliteStore(path) as store:
        service = ConversationService(store)
        sid = service.new_session("parent")
        service.record_worker_usage(sid, run_id="prior", turn_number=1, provider=ProviderName.OPENAI,
                                    model_id="gpt-4o", input_tokens=5, output_tokens=None,
                                    cost_usd=None, complete=False)
        service.close()
    with (SqliteStore(path) as db, patch("providers.ollama_provider.httpx.post") as local,
          patch("providers.openai_provider.OpenAI") as cloud):
        service = ConversationService(db)
        service.load_session(sid)
        ctl = ManualTurns(service, TranscriptManager(service), db)
        local.return_value.json.return_value = {
            "done": True, "done_reason": "stop", "message": {"content": "ok"},
            "eval_count": 3, "prompt_eval_count": 5,
        }
        wire = cloud.return_value.chat.completions.create
        wire.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=5, completion_tokens=3),
        )
        reason = ""
        try:
            if mode == "Worker":
                plan = plan_worker(cfg, db.get_session(sid), (), "draft",
                                   has_unpriced_turns=db.has_unpriced_auto_turns(sid))
                run = WorkerRun(plan, plan.build_worker(), service, db)
                run.worker.start()
                drain(run)
                assert run.snapshot().can_export
            elif mode == "Send":
                ctl.send(cfg.starter_provider, cfg, "draft")
            elif mode == "Step":
                ctl.bridge_step(cfg, "draft")
            else:
                ctl.bridge_auto(cfg, "draft")
            deadline = time.monotonic() + 5
            while ctl.busy and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.002)
            assert not ctl.busy
        except ValueError as exc:
            reason = str(exc)
        finally:
            ctl.close()
            service.close()
        assert wire.call_count + local.call_count == int(allowed)
        if allowed:
            assert not reason
        else:
            assert "spend" in reason.lower() and not db.load_turns(sid)
