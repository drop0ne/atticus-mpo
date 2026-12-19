"""Admission at a confirmed monetary boundary, with only the transport replaced."""
from __future__ import annotations

import json
import math
import time
from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from persistence.sqlite_store import SqliteStore, TurnUsageReceipt
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun
from tests.test_qt_auto_turns import wait_until_idle
from tests.test_r4_budget import PAID, ManualTurns, QApplication, drain
from tests.test_r5_budget import set_cost

CENTS = (2_000, 12_000)
TENTHS = (20_000,) * 10
BOUNDARIES = [
    pytest.param(tokens, cap, id=f"{len(tokens)}-receipts-{cap}")
    for tokens, caps in ((CENTS, ("0.0699", "0.0700", "0.0701")), (TENTHS, ("0.99", "1.00", "1.01")))
    for cap in caps
]


def response(tokens):
    return SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=tokens, completion_tokens=0),
        choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content="synthetic"))],
    )


def confirmed(db, sid, tokens):
    """Price the fixture at $5 per million input tokens independently of production."""
    rows = db._db.execute(
        "SELECT after_state FROM audit_log WHERE session_id=? "
        "AND action IN ('bridge_auto.record_turn','worker.record_usage') ORDER BY id", (sid,),
    )
    receipts = [json.loads(row[0], parse_float=Decimal) for row in rows]
    assert len(receipts) == len(tokens)
    for receipt, count in zip(receipts, tokens, strict=True):
        assert (receipt["provider"], receipt["model_id"]) == ("openai", "gpt-4o")
        assert (receipt["input_tokens"], receipt["output_tokens"]) == (count, 0)
        assert receipt["cost_usd"] == Decimal(count) * Decimal("0.000005")
    return sum(item["cost_usd"] for item in receipts)


@contextmanager
def console(path, sid=None):
    app = QApplication.instance() or QApplication([])
    with SqliteStore(path) as db:
        service = ConversationService(db)
        if sid is None:
            sid = service.new_session("budget")
        else:
            service.load_session(sid)
        ctl = ManualTurns(service, TranscriptManager(service), db)
        try:
            yield app, db, service, ctl, sid
        finally:
            ctl.close()
            service.close()


def start_worker(config, db, sid, service, turns):
    plan = plan_worker(config, db.get_session(sid), (), "measure", turn_limit=turns)
    run = WorkerRun(plan, plan.build_worker(), service, db)
    run.worker.start()
    return run


@pytest.mark.parametrize("route", ["Send", "Step", "Auto", "Worker"])
@pytest.mark.parametrize(("tokens", "cap"), BOUNDARIES)
def test_reopened_paid_route(tmp_path, route, tokens, cap):
    config = replace(PAID, max_spend_usd=float(cap))
    path = tmp_path / "reopened.db"
    with patch("providers.openai_provider.OpenAI") as sdk:
        calls = sdk.return_value.chat.completions.create
        calls.side_effect = [response(n) for n in (*tokens, 20_000)]
        with console(path) as (app, _, _, ctl, sid):
            ctl.bridge_auto(replace(config, max_bridge_turns=len(tokens)), "draft")
            wait_until_idle(app, ctl)
            assert calls.call_count == len(tokens)

        with console(path, sid) as (app, db, service, ctl, sid):
            spent = confirmed(db, sid, tokens)
            prior = db.load_turns(sid)
            error = ""
            try:
                if route == "Send":
                    ctl.send(config.starter_provider, config, "next")
                elif route == "Step":
                    ctl.bridge_step(config, "next")
                elif route == "Auto":
                    ctl.bridge_auto(config, "next")
                else:
                    drain(start_worker(config, db, sid, service, 1))
            except ValueError as exc:
                error = str(exc)
            wait_until_idle(app, ctl)
            assert calls.call_count - len(tokens) == int(spent < Decimal(cap))
            if spent >= Decimal(cap):
                assert "spend" in error.lower()
                assert db.load_turns(sid) == prior
            else:
                assert not error


@pytest.mark.parametrize(("tokens", "cap"), [
    *BOUNDARIES,
    pytest.param((0, 50), "0.00025", id="zero-then-subcent"),
    pytest.param((0, 50), str(math.nextafter(0.00025, math.inf)), id="one-ulp-of-headroom"),
])
def test_auto_continuation(tmp_path, tokens, cap):
    config = replace(PAID, max_spend_usd=float(cap), max_bridge_turns=len(tokens) + 1)
    with console(tmp_path / "auto.db") as (app, db, _, ctl, sid), patch("providers.openai_provider.OpenAI") as sdk:
        calls = sdk.return_value.chat.completions.create
        offered = (*tokens, 20_000)
        calls.side_effect = [response(n) for n in offered]
        ctl.bridge_auto(config, "draft")
        wait_until_idle(app, ctl)
        confirmed(db, sid, offered[:calls.call_count])
        expected = len(tokens) + int(Decimal(sum(tokens)) * Decimal("0.000005") < Decimal(cap))
        assert calls.call_count == expected
        assert len(db.load_turns(sid)) == 1 + expected


@pytest.mark.parametrize(("tokens", "cap"), BOUNDARIES)
def test_worker_stops_or_offers_resume(tmp_path, tokens, cap):
    config = replace(PAID, max_spend_usd=float(cap))
    with console(tmp_path / "worker.db") as (_, db, service, _, sid), patch("providers.openai_provider.OpenAI") as sdk:
        calls = sdk.return_value.chat.completions.create
        calls.side_effect = [response(n) for n in (*tokens, 20_000)]
        run = start_worker(config, db, sid, service, len(tokens) + 1)
        try:
            for _ in tokens[1:]:
                drain(run, paused=True)
                run.resume("continue")
            # At a limit the save acknowledgement itself can end the run.
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                run.poll()
                if run.snapshot().terminal or run.snapshot().can_resume:
                    break
                time.sleep(.002)
            assert calls.call_count == len(tokens)
            spent = confirmed(db, sid, tokens)
            if run.snapshot().can_resume:
                run.resume("last")
                drain(run)
            assert run.snapshot().terminal
            assert calls.call_count - len(tokens) == int(spent < Decimal(cap))
            if spent >= Decimal(cap):
                assert "spend" in run.snapshot().message.lower()
        finally:
            if not run.snapshot().terminal:
                run.discard()
                drain(run)


@pytest.mark.parametrize("cap", ["0.0699", "0.0700", "0.0701"])
def test_paused_resume_checks_historical_float_and_receipts(tmp_path, cap):
    config = replace(PAID, max_spend_usd=float(cap))
    with console(tmp_path / "paused.db") as (_, db, service, _, sid), patch("providers.openai_provider.OpenAI") as sdk:
        calls = sdk.return_value.chat.completions.create
        calls.side_effect = [response(2_000), response(20_000)]
        run = start_worker(config, db, sid, service, 2)
        try:
            drain(run, paused=True)
            db.record_worker_usage(sid, TurnUsageReceipt("other", 1, "openai", "gpt-4o", 12_000, 0, .06, False))
            # Older persisted totals may be one ULP low even after the writer changes.
            set_cost(db, sid, .01 + .06)
            spent = confirmed(db, sid, CENTS)
            if spent < Decimal(cap):
                run.resume("last")
                drain(run)
            else:
                with pytest.raises(ValueError, match="spend"):
                    run.resume("last")
                assert run.snapshot().can_resume
                assert db.get_session(sid).total_cost_usd == .01 + .06
            assert calls.call_count == 1 + int(spent < Decimal(cap))
        finally:
            if not run.snapshot().terminal:
                run.discard()
                drain(run)


@pytest.mark.parametrize("route", ["Send", "Step", "Auto", "Worker"])
def test_receipt_and_ordinary_charge_share_a_limit(tmp_path, route):
    # A prior legitimate cost need not have a Worker or Auto receipt.
    cfg = replace(PAID, max_spend_usd=.07)
    with console(tmp_path / "mixed.db") as (app, db, service, ctl, sid), patch("providers.openai_provider.OpenAI") as sdk:
        calls = sdk.return_value.chat.completions.create
        calls.side_effect = [response(2_000), response(12_000), response(1)]
        ctl.send(cfg.starter_provider, cfg, "first")
        wait_until_idle(app, ctl)
        if route == "Worker":
            drain(start_worker(cfg, db, sid, service, 1))
        elif route == "Auto":
            ctl.bridge_auto(cfg, "second")
        elif route == "Step":
            ctl.bridge_step(cfg, "second")
        else:
            ctl.send(cfg.starter_provider, cfg, "second")
        wait_until_idle(app, ctl)
        assert calls.call_count == 2
        with pytest.raises(ValueError, match="spend"):
            ctl.send(cfg.starter_provider, cfg, "third")
        assert calls.call_count == 2


def test_single_input_token_at_exact_cap(tmp_path):
    config = replace(PAID, max_spend_usd=.000005, max_bridge_turns=2)
    with console(tmp_path / "one.db") as (app, db, _, ctl, sid), patch("providers.openai_provider.OpenAI") as sdk:
        calls = sdk.return_value.chat.completions.create
        calls.return_value = response(1)
        ctl.bridge_auto(config, "draft")
        wait_until_idle(app, ctl)
        assert calls.call_count == 1
        assert confirmed(db, sid, (1,)) == Decimal("0.000005")
