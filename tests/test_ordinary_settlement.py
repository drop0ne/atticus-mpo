"""Real same-file Worker settlements around an ordinary Send or Step usage write."""
from __future__ import annotations

import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from unittest.mock import patch

import pytest

from core.errors import PersistenceError
from persistence.sqlite_store import SqliteStore, TurnUsageReceipt
from services.conversation_service import ConversationService
from services.cost_service import estimate_turn_cost
from services.transcript_manager import TranscriptManager
from tests.test_auto_spending import paid_response
from tests.test_qt_auto_turns import wait_until_idle
from tests.test_r4_budget import PAID, ManualTurns, QApplication
from tests.test_worker_retirement import unpaid_worker

FINITE = replace(PAID, max_spend_usd=.15)
BILL = TurnUsageReceipt("peer", 1, "openai", "gpt-4o", 20_000, 0, .10, False)


def request(ctl, config, route):
    if route == "Send":
        ctl.send(config.starter_provider, config, "draft")
    elif route == "Auto":
        ctl.bridge_auto(config, "draft")
    else:
        ctl.bridge_step(config, "draft")


@pytest.mark.parametrize("route", ["Send", "Step"])
@pytest.mark.parametrize("recover", [False, True])
@pytest.mark.parametrize("timing", ["before", "pricing", "writing", "after"])
def test_ordinary_usage_preserves_settlement(tmp_path, route, recover, timing):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "paired.db"
    with patch("providers.openai_provider.OpenAI") as sdk:
        call = sdk.return_value.chat.completions.create
        call.return_value = paid_response()
        with (SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc,
              closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl,
              ThreadPoolExecutor(max_workers=1) as pool):
            sid = svc.new_session("same")
            other = peer.new_session("same")
            if recover:
                unpaid_worker(db, peer, sid, "read")
            witnesses = []
            writing = threading.Event()
            attempts = []

            def settle():
                if timing == "writing":
                    # Check the competing writer cannot enter while totals are
                    # being updated. Never await its completion from the hook.
                    try:
                        peer._db.execute("PRAGMA busy_timeout=0")
                        peer._db.execute("BEGIN IMMEDIATE")
                    except sqlite3.OperationalError as exc:
                        witnesses.append(exc.sqlite_errorcode)
                    else:
                        peer._db.rollback()
                    finally:
                        peer._db.execute("PRAGMA busy_timeout=5000")
                        writing.set()
                if recover:
                    peer.retry_worker_usage(sid)
                    peer.retry_worker_usage(sid)
                else:
                    assert peer.record_worker_usage(sid, BILL)
                return peer.get_session(sid).total_cost_usd

            def price(provider, model, inputs, outputs):
                # Preflight may ask for a one-token estimate. Only intervene
                # when pricing the actual provider result on the GUI thread.
                if timing == "pricing" and inputs == 20_000:
                    attempts.append(pool.submit(settle))
                    assert attempts[-1].result(timeout=5) == .10
                return estimate_turn_cost(provider, model, inputs, outputs)

            def trace(sql):
                if timing == "writing" and "UPDATE sessions SET total_tokens=" in sql and not attempts:
                    attempts.append(pool.submit(settle))
                    witnesses.append(writing.wait(timeout=5))

            if timing == "before":
                attempts.append(pool.submit(settle))
                assert attempts[0].result(timeout=5) == .10
            db._db.set_trace_callback(trace)
            try:
                with patch("ui.qt_turns.estimate_turn_cost", price):
                    request(ctl, replace(FINITE, max_spend_usd=None) if recover else FINITE, route)
                    wait_until_idle(app, ctl)
            finally:
                db._db.set_trace_callback(None)
            if timing == "after":
                attempts.append(pool.submit(settle))
            attempt, = attempts
            assert attempt.result(timeout=5) == (.10 if timing in ("before", "pricing") else .20)
            if timing == "writing":
                assert witnesses == [sqlite3.SQLITE_BUSY, True]
            assert call.call_count == 1 + recover
            assert peer.get_session(other).total_cost_usd == 0
            assert len(db.load_turns(sid)) == 2
            assert not peer.has_unpriced_worker_turns(sid)

        with (SqliteStore(path) as db, closing(ConversationService(db)) as svc,
              closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl):
            svc.load_session(sid)
            info = db.get_session(sid)
            assert (info.total_input_tokens, info.total_cost_usd) == (40_000, .20)
            assert (info.total_tokens, info.total_output_tokens) == (0, 0)
            worker, = db.audit.query(action="worker.record_usage", session_id=sid)
            assert json.loads(worker["after_state"])["cost_usd"] == .10
            ordinary, = db.audit.query(action="session.update_usage")
            assert ordinary["target_id"] == sid
            assert json.loads(ordinary["after_state"])["total_cost_usd"] == (
                .20 if timing in ("before", "pricing") else .10
            )
            with pytest.raises(ValueError, match="spend"):
                request(ctl, FINITE, route)
            assert call.call_count == 1 + recover


@pytest.mark.parametrize("route", ["Send", "Step"])
@pytest.mark.parametrize("legacy", [False, True])
def test_peer_output_and_prior_tokens_count_once(tmp_path, route, legacy):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "tokens.db"
    with (SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc,
          closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl,
          patch("providers.openai_provider.OpenAI") as sdk):
        sid = svc.new_session("tokens")
        svc.finalize_stream_turn(PAID.starter_provider, "old", 8)
        if not legacy:
            db.update_session_usage(sid, total_tokens=8, total_output_tokens=8, total_input_tokens=3,
                                    total_cost_usd=.001, total_tts_cost_usd=.0005, total_tts_input_tokens=1)
        call = sdk.return_value.chat.completions.create
        call.return_value = paid_response()
        call.return_value.usage.prompt_tokens = 1
        call.return_value.usage.completion_tokens = 2

        def price(provider, model, inputs, outputs):
            if (inputs, outputs) == (1, 2):
                assert peer.record_worker_usage(sid, replace(BILL, output_tokens=3, cost_usd=.100045))
            return estimate_turn_cost(provider, model, inputs, outputs)

        with patch("ui.qt_turns.estimate_turn_cost", price):
            request(ctl, FINITE, route)
            wait_until_idle(app, ctl)
        call.assert_called_once()
        assert len(peer.audit.query(action="worker.record_usage")) == 1
        info = peer.get_session(sid)
        assert (info.total_tokens, info.total_output_tokens) == (13, 13)
        assert info.total_input_tokens == (20_001 if legacy else 20_004)
        assert info.total_cost_usd == (.10008 if legacy else .10108)
        assert (info.total_tts_input_tokens, info.total_tts_cost_usd) == ((0, 0.) if legacy else (1, .0005))


@pytest.mark.parametrize("route", ["Send", "Step", "Auto"])
def test_reset_cannot_split_native_dispatch_and_usage(tmp_path, route):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "reset.db"
    with (SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc,
          closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl,
          patch("providers.openai_provider.OpenAI") as sdk):
        sid = svc.new_session("same")
        other = peer.new_session("same")
        entered, release = threading.Event(), threading.Event()

        def respond(**kwargs):
            entered.set()
            assert release.wait(timeout=5)
            return paid_response()

        call = sdk.return_value.chat.completions.create
        call.side_effect = respond
        request(ctl, FINITE, route)
        try:
            assert entered.wait(timeout=5)
            peer.clear_session_turns(other)
            with pytest.raises(PersistenceError):
                peer.clear_session_turns(sid)
            with pytest.raises(PersistenceError):
                svc.clear_transcript()
        finally:
            release.set()
            wait_until_idle(app, ctl)
        call.assert_called_once()
        assert peer.get_session(sid).total_cost_usd == .10
        assert len(peer.load_turns(sid)) == 2
        peer.clear_session_turns(sid)
        assert db.get_session(sid).total_cost_usd == 0


@pytest.mark.parametrize("failure", ["budget", "startup", "provider", "write"])
def test_rejected_or_failed_request_releases_reset_guard(tmp_path, failure):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "cleanup.db"
    with (SqliteStore(path) as db, SqliteStore(path) as peer, closing(ConversationService(db)) as svc,
          closing(ManualTurns(svc, TranscriptManager(svc), db)) as ctl,
          patch("providers.openai_provider.OpenAI") as sdk):
        sid = svc.new_session("cleanup")
        call = sdk.return_value.chat.completions.create
        call.return_value = paid_response()
        if failure == "budget":
            with pytest.raises(ValueError, match="spend"):
                request(ctl, replace(FINITE, max_spend_usd=0.), "Send")
        elif failure == "startup":
            with patch("ui.qt_turns.build_turn_adapter", side_effect=RuntimeError("fixture")):
                request(ctl, FINITE, "Send")
        else:
            if failure == "provider":
                call.side_effect = RuntimeError("fixture")
            else:
                db._db.execute("""CREATE TEMP TRIGGER reject_delta BEFORE UPDATE OF total_input_tokens
                                  ON sessions BEGIN SELECT RAISE(ABORT,'fixture'); END""")
            request(ctl, FINITE, "Send")
            wait_until_idle(app, ctl)
        assert not ctl.busy
        assert db.get_session(sid).total_cost_usd == 0
        assert call.call_count == int(failure in ("provider", "write"))
        peer.clear_session_turns(sid)
        assert not db.load_turns(sid)
