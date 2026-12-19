"""A fresh paid action must still account for earlier acknowledged Auto turns."""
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
from tests.test_auto_evidence import CHANGES, RECEIPTS, change_first_receipt
from tests.test_auto_spending import deny_reads, paid_response
from tests.test_qt_auto_turns import wait_until_idle
from tests.test_r4_budget import LOCAL, PAID, ManualTurns, QApplication, drain

CAP = replace(PAID, max_spend_usd=.15)


@pytest.fixture
def cloud():
    with patch("providers.openai_provider.OpenAI") as sdk:
        request = sdk.return_value.chat.completions.create
        request.return_value = paid_response()
        yield request


def two_responses(db, app, cloud, fault, *, reduce=True):
    with closing(ConversationService(db)) as svc:
        sid = svc.new_session("same")
        if fault in CHANGES:
            change_first_receipt(db._db, fault, 2, reduce)
        with closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl:
            ctl.bridge_auto(replace(CAP if reduce else PAID, max_bridge_turns=3), "start")
            worker = ctl._worker
            with (patch.object(worker, "acknowledge_turn", wraps=worker.acknowledge_turn) as ack,
                  patch.object(svc, "commit_auto_response", wraps=svc.commit_auto_response) as saves):
                wait_until_idle(app, ctl)
            assert cloud.call_count == saves.call_count == ack.call_count == 2
            assert [call.args[1] for call in ack.call_args_list] == [1, 2]
            assert all(call.kwargs["saved"] for call in ack.call_args_list)
            assert "spend" in ack.call_args.kwargs["stop_reason"].lower()
        if fault in CHANGES:
            db._db.execute("DROP TRIGGER alter_prior")
            injected = db._db.execute("SELECT * FROM injected ORDER BY id").fetchall()
            assert injected and db._db.execute(RECEIPTS + " ORDER BY id").fetchall() == injected
        assert [turn.cost_usd for turn in db.load_turns(sid)] == [0, .10, .10]
        assert db.get_session(sid).total_cost_usd == (.10 if fault in CHANGES and reduce else .20)
        return sid


def request_once(db, sid, app, route, config):
    with closing(ConversationService(db)) as svc:
        svc.load_session(sid)
        with closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl:
            if route == "Worker":
                # The direct execution boundary must protect even an already accepted plan.
                plan = plan_worker(config, db.get_session(sid), (), "next")
                run = WorkerRun(plan, plan.build_worker(), svc, db)
                run.worker.start()
                drain(run)
            elif route == "Send":
                ctl.send(config.starter_provider, config, "next")
            elif route == "Step":
                ctl.bridge_step(config, "next")
            else:
                ctl.bridge_auto(config, "next")
            wait_until_idle(app, ctl)


@pytest.mark.parametrize("route", ["Send", "Step", "Auto", "Worker"])
@pytest.mark.parametrize("boundary", ["same", "reopen", "reset"])
@pytest.mark.parametrize("fault", ["clean", "missing", "cost"])
def test_rechecking_auto_before_new_paid_action(tmp_path, cloud, route, boundary, fault):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "period.db"

    def attempt(db, sid):
        receipts = db._db.execute(RECEIPTS + " ORDER BY id").fetchall()
        turns = db.load_turns(sid)
        if boundary == "reset":
            db.clear_session_turns(sid)
            assert not db.load_turns(sid)
            request_once(db, sid, app, route, CAP)
            assert cloud.call_count == 3 and db.get_session(sid).total_cost_usd == .10
        else:
            with pytest.raises(ValueError, match="spend"):
                request_once(db, sid, app, route, CAP)
            assert cloud.call_count == 2
            assert db.load_turns(sid) == turns
            assert db._db.execute(RECEIPTS + " ORDER BY id").fetchall() == receipts

    with SqliteStore(path) as original:
        sid = two_responses(original, app, cloud, fault)
        if boundary == "same":
            attempt(original, sid)
            return
    del original
    with SqliteStore(path) as reopened:
        attempt(reopened, sid)


@pytest.mark.parametrize("fault", CHANGES)
def test_mismatch_still_blocks_when_the_total_is_intact(tmp_path, cloud, fault):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "higher.db"
    with SqliteStore(path) as db:
        sid = two_responses(db, app, cloud, fault, reduce=False)
    with SqliteStore(path) as reopened:
        with pytest.raises(ValueError, match="spend"):
            request_once(reopened, sid, app, "Send", PAID)
        assert cloud.call_count == 2


def test_contradiction_only_holds_finite_paid_actions_for_its_period(tmp_path, cloud):
    app = QApplication.instance() or QApplication([])
    with SqliteStore(tmp_path / "scope.db") as db, patch("providers.ollama_provider.httpx.post") as local:
        sid = two_responses(db, app, cloud, "missing")
        other = db.new_session("same")
        request_once(db, other, app, "Auto", CAP)
        assert cloud.call_count == 3
        local.return_value.json.return_value = {
            "done": True, "done_reason": "stop", "message": {"content": "local"},
            "prompt_eval_count": 5, "eval_count": 0,
        }
        request_once(db, sid, app, "Auto", LOCAL)
        local.assert_called_once()
        request_once(db, sid, app, "Send", replace(PAID, max_spend_usd=None))
        assert cloud.call_count == 4
        db._db.execute("""CREATE TEMP TRIGGER deny_clear BEFORE INSERT ON audit_log
                        WHEN NEW.action='session.clear_turns' BEGIN SELECT RAISE(ABORT, 'test'); END""")
        with pytest.raises(PersistenceError):
            db.clear_session_turns(sid)
        with pytest.raises(ValueError, match="spend"):
            request_once(db, sid, app, "Send", PAID)
        assert cloud.call_count == 4
        db._db.execute("DROP TRIGGER deny_clear")
        db.clear_session_turns(sid)
        request_once(db, sid, app, "Auto", CAP)
        assert cloud.call_count == 5 and db.get_session(other).total_cost_usd == .10


def test_transient_read_failure_does_not_poison_clean_evidence(tmp_path, cloud):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "read.db"
    with SqliteStore(path) as db, closing(ConversationService(db)) as svc:
        sid = svc.new_session("session")
        save = svc.commit_auto_response

        def denied(*args, **kwargs):
            result = save(*args, **kwargs)
            db._db.set_authorizer(deny_reads("audit_log"))
            return result

        with closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl:
            ctl.bridge_auto(replace(PAID, max_bridge_turns=3), "first")
            with patch.object(svc, "commit_auto_response", side_effect=denied):
                wait_until_idle(app, ctl)
            assert cloud.call_count == 1
        db._db.set_authorizer(None)
    with SqliteStore(path) as reopened:
        request_once(reopened, sid, app, "Auto", PAID)
        assert cloud.call_count == 2 and reopened.get_session(sid).total_cost_usd == .20


def test_missing_auto_receipt_cannot_look_like_an_empty_unbilled_response(tmp_path, cloud):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "empty.db"
    with SqliteStore(path) as db, closing(ConversationService(db)) as svc:
        sid = svc.new_session("same")
        svc.commit_auto_response(sid, run_id="empty", turn_number=1, provider=PAID.starter_provider,
                                 model_id="gpt-4o", text="", input_tokens=20_000, output_tokens=0,
                                 cost_usd=.10, complete=False)
        assert not db.load_turns(sid)
        with db._db:
            assert db._db.execute("DELETE FROM audit_log WHERE action='bridge_auto.record_turn'").rowcount == 1
    with SqliteStore(path) as reopened:
        with pytest.raises(ValueError, match="spend"):
            request_once(reopened, sid, app, "Auto", PAID)
        cloud.assert_not_called()


def test_save_cannot_succeed_without_its_independent_confirmation(tmp_path):
    with SqliteStore(tmp_path / "confirmation.db") as db, closing(ConversationService(db)) as svc:
        sid = svc.new_session("same")
        db._db.execute("""CREATE TEMP TRIGGER deny_confirmation BEFORE INSERT ON audit_log
                        WHEN NEW.action<>'bridge_auto.record_turn' BEGIN SELECT RAISE(IGNORE); END""")
        with pytest.raises(PersistenceError):
            svc.commit_auto_response(sid, run_id="first", turn_number=1, provider=PAID.starter_provider,
                                     model_id="gpt-4o", text="answer", input_tokens=20_000, output_tokens=0,
                                     cost_usd=.10, complete=True)
        assert db.get_session(sid).total_cost_usd == 0
        assert not db.load_turns(sid) and not db._db.execute(RECEIPTS).fetchall()
        assert not svc.get_transcript()


def test_legacy_auto_usage_and_mixed_runs_do_not_require_repricing(tmp_path, cloud):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "legacy.db"
    with SqliteStore(path) as db, closing(ConversationService(db)) as svc:
        sid = svc.new_session("same")
        svc.commit_auto_response(sid, run_id="older", turn_number=1, provider=PAID.starter_provider,
                                 model_id="legacy", text="old", input_tokens=20_000, output_tokens=0,
                                 cost_usd=.01, complete=True)
        # Restore the old receipt shape on this disposable database only.
        with db._db:
            db._db.execute("DELETE FROM audit_log WHERE action='bridge_auto.commitment'")
            db._db.execute("UPDATE audit_log SET detail=NULL WHERE action='bridge_auto.record_turn'")
        old = db._db.execute(RECEIPTS).fetchone()
    with SqliteStore(path) as reopened, patch("providers.ollama_provider.httpx.post") as local:
        local.return_value.json.return_value = {
            "done": True, "done_reason": "stop", "message": {"content": "local"},
            "prompt_eval_count": 5, "eval_count": 0,
        }
        mixed = replace(PAID, enabled_providers=("openai", "ollama"), ollama_model=LOCAL.ollama_model,
                        max_bridge_turns=2)
        request_once(reopened, sid, app, "Auto", mixed)
        local.assert_called_once()
        request_once(reopened, sid, app, "Auto", CAP)
        assert cloud.call_count == 2
        assert reopened.get_session(sid).total_cost_usd == .21
        assert reopened._db.execute(RECEIPTS + " ORDER BY id").fetchone() == old


def test_later_acknowledgement_witnesses_missing_first_pair(tmp_path, cloud):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "gap.db"
    with SqliteStore(path) as db:
        db._db.execute("""CREATE TEMP TRIGGER remove_first AFTER INSERT ON audit_log
            WHEN NEW.action='bridge_auto.record_turn' AND NEW.target_id=NEW.correlation_id||':2'
            BEGIN
                DELETE FROM audit_log WHERE correlation_id=NEW.correlation_id
                    AND target_id=NEW.correlation_id||':1';
            END""")
        sid = two_responses(db, app, cloud, "clean", reduce=False)
        assert len(db._db.execute(RECEIPTS).fetchall()) == 1
    with SqliteStore(path) as reopened:
        with pytest.raises(ValueError, match="spend"):
            request_once(reopened, sid, app, "Send", PAID)
        assert cloud.call_count == 2
