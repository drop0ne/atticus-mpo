"""Only verified spending may authorize the next finite paid Qt Auto dispatch."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun
from tests.test_qt_auto_turns import wait_until_idle
from tests.test_r4_accounting import MEASURED
from tests.test_r4_budget import LOCAL, PAID, ManualTurns, QApplication, drain


def deny_reads(table):
    def authorize(action, name, *_):
        return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_READ and name == table else sqlite3.SQLITE_OK
    return authorize


def paid_response():
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="paid"), finish_reason="stop")],
                           usage=SimpleNamespace(prompt_tokens=20_000, completion_tokens=0))


@pytest.mark.parametrize(("fault", "limit", "expected"), [
    ("contradiction", .05, 1), ("contradiction", 1., 1),
    ("audit_log", 1., 1), ("sessions", 1., 1),
    ("clean", .05, 1), ("clean", 1., 2), ("reset", 1., 2),
    ("contradiction", None, 2), ("local", .05, 2), ("mixed", 1., 1),
    ("interrupt", 1., 1), ("missing", 1., 1), ("mismatch", 1., 1),
])
def test_auto_rechecks_spending_after_save_before_ack(tmp_path, fault, limit, expected):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "auto.db"
    config = replace(LOCAL if fault == "local" else PAID, max_spend_usd=limit, max_bridge_turns=2)
    if fault == "mixed":
        config = replace(config, enabled_providers=("ollama", "openai"), starter_provider=LOCAL.starter_provider,
                         ollama_model=LOCAL.ollama_model)
    with (SqliteStore(path) as db, patch("providers.openai_provider.OpenAI") as sdk,
          patch("providers.ollama_provider.httpx.post") as local):
        cloud = sdk.return_value.chat.completions.create
        cloud.return_value = paid_response()
        local.return_value.json.return_value = {
            "done": True, "done_reason": "stop", "message": {"content": "local"},
            "prompt_eval_count": 5, "eval_count": 0,
        }
        sid = db.new_session("session")
        if fault in ("reset", "local", "mixed"):
            db.record_worker_usage(sid, MEASURED)
            if fault == "reset":
                db.clear_session_turns(sid)
            elif fault == "local":
                db._db.execute("UPDATE sessions SET total_cost_usd=0")
                db._db.commit()
        if fault == "contradiction":
            db._db.execute("""CREATE TEMP TRIGGER zero_total AFTER INSERT ON audit_log
                              WHEN NEW.action='bridge_auto.record_turn'
                              BEGIN UPDATE sessions SET total_cost_usd=0 WHERE id=NEW.session_id; END""")
        svc = ConversationService(db)
        svc.load_session(sid)
        ctl = ManualTurns(svc, TranscriptManager(svc), db)
        status = []
        ctl.status.connect(status.append)
        save = svc.commit_auto_response

        def commit(*args, **kwargs):
            result = save(*args, **kwargs)
            if fault in ("sessions", "audit_log"):
                db._db.set_authorizer(deny_reads(fault))
            elif fault == "interrupt":
                db._db.set_progress_handler(lambda: 1, 1)
            elif fault in ("missing", "mismatch"):
                with db._db:
                    db._db.execute("UPDATE sessions SET total_cost_usd=0 WHERE id=?", (sid,))
                    if fault == "missing":
                        db._db.execute("DELETE FROM audit_log WHERE action='bridge_auto.record_turn'")
                    else:
                        db._db.execute("UPDATE audit_log SET after_state=json_set(after_state, '$.cost_usd', 0) "
                                       "WHERE action='bridge_auto.record_turn'")
            elif fault == "mixed":
                db._db.execute("UPDATE sessions SET total_cost_usd=0")
                db._db.commit()
            return result

        try:
            ctl.bridge_auto(config, "draft")
            worker = ctl._worker
            with (patch.object(worker, "acknowledge_turn", wraps=worker.acknowledge_turn) as ack,
                  patch.object(svc, "commit_auto_response", side_effect=commit) as saves):
                wait_until_idle(app, ctl)
            assert cloud.call_count + local.call_count == expected, ack.call_args_list[0].kwargs
            assert saves.call_count == ack.call_count == expected
            first = ack.call_args_list[0].kwargs
            assert first["saved"] and bool(first["stop_reason"]) == (expected == 1)
            if expected == 1:
                assert "spend" in first["stop_reason"].lower()
                assert first["stop_reason"] in status[-1]
            assert len(svc.get_transcript()) == 1 + expected
        finally:
            db._db.set_progress_handler(None, 0)
            db._db.set_authorizer(None)
            ctl.close()
            svc.close()
    with SqliteStore(path) as db:
        is_local = fault in ("local", "mixed")
        assert [t.text for t in db.load_turns(sid)] == ["draft"] + ["local" if is_local else "paid"] * expected
        receipts = db.audit.query(action="bridge_auto.record_turn", session_id=sid)
        if fault in ("missing", "mismatch"):
            assert len(receipts) == int(fault == "mismatch")
            assert db.get_session(sid).total_input_tokens == 20_000
            assert db.get_session(sid).total_cost_usd == 0
            return
        assert len(receipts) == expected
        assert all(json.loads(r["after_state"])["cost_usd"] == (0 if is_local else .10) for r in receipts)
        assert db.get_session(sid).total_input_tokens == (5 + 5 * expected if is_local else 20_000 * expected)
        assert db.get_session(sid).total_cost_usd == (0 if is_local or fault == "contradiction" else .10 * expected)


@pytest.mark.parametrize("mode", ["Send", "Step", "Auto", "Worker", "Resume"])
def test_finite_paid_preflight_cannot_verify_receipts(tmp_path, mode):
    app = QApplication.instance() or QApplication([])
    with SqliteStore(tmp_path / "guard.db") as db, patch("providers.openai_provider.OpenAI") as sdk:
        cloud = sdk.return_value.chat.completions.create
        cloud.return_value = paid_response()
        svc = ConversationService(db)
        sid = svc.new_session("session")
        ctl = ManualTurns(svc, TranscriptManager(svc), db)
        run = None
        try:
            if mode == "Resume":
                plan = plan_worker(PAID, db.get_session(sid), (), "fixture", turn_limit=2)
                run = WorkerRun(plan, plan.build_worker(), svc, db)
                run.worker.start()
                drain(run, paused=True)
                cloud.assert_called_once()
                cloud.reset_mock()
            db._db.set_authorizer(deny_reads("audit_log"))
            with pytest.raises(ValueError, match="spend"):
                if mode == "Send":
                    ctl.send(PAID.starter_provider, PAID, "draft")
                elif mode == "Step":
                    ctl.bridge_step(PAID, "draft")
                elif mode == "Auto":
                    ctl.bridge_auto(PAID, "draft")
                elif mode == "Worker":
                    plan_worker(PAID, db.get_session(sid), (), "fixture",
                                has_unpriced_turns=db.has_unpriced_auto_turns(sid))
                else:
                    run.resume("continue")
            assert app and not ctl.busy and not db.load_turns(sid)
            cloud.assert_not_called()
        finally:
            db._db.set_authorizer(None)
            if run and not run.snapshot().terminal:
                run.discard()
                drain(run)
            ctl.close()
            svc.close()
