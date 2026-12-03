"""Drive the native Auto consumer through its actual timer/SQLite boundaries offline."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import replace
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication

from core.events import OUTPUT_CHUNK, TURN_COMPLETED, TURN_STARTED, SessionEvent
from core.session_executor import SessionTurnResult
from core.types import ProgramSettings, ProviderName, SecretStr, Speaker
from persistence.sqlite_store import SqliteStore
from services.bridge_run import BridgeRunPlan
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from ui.qt_turns import ManualTurns


@pytest.fixture
def workbench(tmp_path):
    application = QApplication.instance() or QApplication([])
    with SqliteStore(tmp_path / "auto.db") as store:
        svc = ConversationService(store)
        sid = svc.new_session("same")
        ctl = ManualTurns(svc, TranscriptManager(svc), store)
        try:
            yield application, ctl, svc, store, sid
        finally:
            ctl.close()
            svc.close()
            assert application


@pytest.fixture
def console(workbench, monkeypatch):
    _, ctl, svc, store, sid = workbench
    worker = Mock(session_id="run")
    worker.get_result.return_value = None
    worker.drain_events.return_value = []
    monkeypatch.setattr(BridgeRunPlan, "build_worker", lambda self, seed: worker)
    return ctl, svc, store, sid, worker


def event(kind, *, run="run", **fields):
    return SessionEvent(run, kind, payload={"turn_number": 1, "provider": "openai",
                                          "model_id": "actual-model", **fields})


def terminal(**fields):
    return event(TURN_COMPLETED, **{"text": "final", "input_tokens": 5, "output_tokens": 3,
                                    "complete": True, **fields})


def config(**fields):
    return replace(ProgramSettings(openai_key=SecretStr("test"), enabled_providers=("openai",)), **fields)


def test_idempotent_commit_foreign_events_and_close(console):
    ctl, svc, store, sid, worker = console
    ctl.bridge_auto(config(), "draft")
    with pytest.raises(ValueError, match="current request"):
        ctl.bridge_auto(config(), "dup")
    chunk = event(OUTPUT_CHUNK, streaming=True, chunk_number=1, text="preview")
    worker.drain_events.return_value = [event(TURN_STARTED), chunk, terminal(run="foreign"), terminal(), terminal(), chunk]
    ctl._poll()
    assert [t.text for t in svc.get_transcript()] == ["draft", "final"]
    assert store.get_session(sid).total_input_tokens == 5
    assert store.get_session(sid).total_output_tokens == 3
    worker.acknowledge_turn.assert_called_once()
    ctl.close()
    assert not ctl.busy
    assert [t.text for t in store.load_turns(sid)] == ["draft", "final"]


def test_session_change_never_writes_to_either_transcript(console):
    ctl, svc, store, sid, worker = console
    ctl.bridge_auto(config(), "draft")
    worker.drain_events.return_value = [event(TURN_STARTED), event(OUTPUT_CHUNK, streaming=True, chunk_number=1, text="preview")]
    ctl._poll()
    other = svc.new_session("same")
    worker.drain_events.return_value = [terminal()]
    ctl._poll()
    assert not ctl.busy
    assert [t.text for t in store.load_turns(sid)] == ["draft"]
    assert not store.load_turns(other)
    worker.acknowledge_turn.assert_not_called()


def test_save_failure_stops_without_retrying_preview(console, monkeypatch):
    from core.errors import PersistenceError

    ctl, svc, store, sid, worker = console
    ctl.bridge_auto(config(), "draft")
    failure = Mock(side_effect=PersistenceError("disk full"))
    monkeypatch.setattr(svc, "commit_auto_response", failure)
    worker.drain_events.return_value = [event(TURN_STARTED), event(OUTPUT_CHUNK, streaming=True, chunk_number=1, text="preview"), terminal()]
    status = []
    ctl.status.connect(status.append)
    ctl._poll()
    assert not ctl.busy and "disk full" in status[-1]
    assert [t.text for t in store.load_turns(sid)] == ["draft"]
    worker.cancel_and_discard.assert_called()
    failure.assert_called_once()


def test_validation_rejection_command_and_startup_failure(console):
    ctl, _, store, sid, worker = console
    with pytest.raises(ValueError):
        ctl.bridge_auto(config(openai_key=SecretStr("")), "draft")
    assert not store.load_turns(sid)
    ctl.bridge_auto(config(), "/help")
    worker.start.assert_not_called()
    statuses = []
    ctl.status.connect(statuses.append)
    worker.start.side_effect = RuntimeError("thread fixture")
    ctl.bridge_auto(config(), "one draft")
    assert not ctl.busy and "thread fixture" in statuses[-1]
    assert [t.text for t in store.load_turns(sid)].count("one draft") == 1


def test_budget_unknown_usage_stops_after_saving(console):
    ctl, _, store, sid, worker = console
    cfg = config(max_spend_usd=10.0, openai_model="gpt-4o")
    ctl.bridge_auto(cfg, "draft")
    worker.drain_events.return_value = [event(TURN_STARTED), terminal(input_tokens=None)]
    ctl._poll()
    assert [t.text for t in store.load_turns(sid)] == ["draft", "final"]
    kwargs = worker.acknowledge_turn.call_args.kwargs
    assert kwargs["saved"] and "spend" in kwargs["stop_reason"].lower()
    ctl.close()
    with pytest.raises(ValueError):
        ctl.bridge_auto(cfg, "new draft")


@pytest.mark.parametrize("failure", [
    event(OUTPUT_CHUNK, streaming=True, chunk_number=2, text="wrong", model_id="foreign"),
    event(OUTPUT_CHUNK, streaming=True, chunk_number=3, text="gap"),
    terminal(text=42),
])
def test_partial_preserved_once_at_malformed_boundary(console, failure):
    ctl, _, store, sid, worker = console
    ctl.bridge_auto(config(), "draft")
    preview = event(OUTPUT_CHUNK, streaming=True, chunk_number=1, text="prefix")
    worker.drain_events.return_value = [event(TURN_STARTED), preview, preview, failure]
    ctl._poll()
    assert not ctl.busy
    assert [t.text for t in store.load_turns(sid)] == ["draft", "prefix"]
    worker.acknowledge_turn.assert_not_called()
    worker.cancel_and_discard.assert_called()


def test_empty_terminal_preserves_usage_and_stops_without_blank_transcript(console):
    ctl, _, store, sid, worker = console
    ctl.bridge_auto(config(), "draft")
    worker.drain_events.return_value = [event(TURN_STARTED), terminal(text=" ")]
    ctl._poll()
    assert [t.text for t in store.load_turns(sid)] == ["draft"]
    info = store.get_session(sid)
    assert (info.total_input_tokens, info.total_output_tokens) == (5, 3)
    assert "no terminal text" in worker.acknowledge_turn.call_args.kwargs["stop_reason"]


def wait_until_idle(app, ctl):
    deadline = time.monotonic() + 5
    while ctl.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert not ctl.busy


def test_real_worker_waits_for_durable_turn_then_rotates(workbench, monkeypatch):
    app, ctl, svc, store, sid = workbench
    calls = []
    started = threading.Event()

    class Adapter:
        def __init__(self, provider):
            self.provider = provider
            self.dispatch_model_id = provider.value + "-resolved"

        def execute_typed(self, *, history, objective, on_chunk, stop_event):
            calls.append((self.provider, [t.speaker for t in history]))
            on_chunk("transient")
            started.set()
            return SessionTurnResult(success=True, text=self.provider.value + " final",
                                     model_id=self.dispatch_model_id, provider=self.provider.value,
                                     input_tokens=4, output_tokens=3)

    monkeypatch.setattr("services.bridge_run.build_turn_adapter",
                        lambda provider, config, seed: Adapter(provider))
    cfg = config(enabled_providers=("openai", "ollama", "anthropic"), participant_order=("ollama", "openai", "anthropic"),
                 starter_provider=ProviderName.ANTHROPIC, ollama_model="local", anthropic_key=SecretStr("fixture"), max_bridge_turns=3)
    statuses = []
    ctl.status.connect(statuses.append)
    ctl.bridge_auto(cfg, "once")
    assert started.wait(2)
    # Deliberately leave Qt's queue undrained: the second request must not begin.
    time.sleep(0.05)
    assert len(calls) == 1 and [t.text for t in store.load_turns(sid)] == ["once"]
    wait_until_idle(app, ctl)
    assert calls == [
        (ProviderName.ANTHROPIC, [Speaker.USER]),
        (ProviderName.OLLAMA, [Speaker.USER, Speaker.ANTHROPIC]),
        (ProviderName.OPENAI, [Speaker.USER, Speaker.ANTHROPIC, Speaker.OLLAMA]),
    ]
    assert [t.text for t in svc.load_session(sid)] == ["once", "anthropic final", "ollama final", "openai final"]
    info = store.get_session(sid)
    assert (info.total_input_tokens, info.total_output_tokens) == (12, 9)
    assert "3/3" in statuses[-1] and "limit" in statuses[-1].lower()


def test_real_worker_stop_retains_authoritative_partial(workbench, monkeypatch):
    app, ctl, _, store, sid = workbench
    started = threading.Event()
    calls = []

    class Adapter:
        dispatch_model_id = "offline"

        def execute_typed(self, *, history, objective, on_chunk, stop_event):
            calls.append(1)
            on_chunk("preview")
            started.set()
            assert stop_event.wait(3)
            return SessionTurnResult(success=False, text="authoritative partial", complete=False,
                                     provider="openai", model_id=self.dispatch_model_id, cancelled=True,
                                     metrics={"output_tokens_known": False})

    monkeypatch.setattr("services.bridge_run.build_turn_adapter", lambda provider, config, seed: Adapter())
    ctl.bridge_auto(config(), "ask")
    assert started.wait(2)
    ctl.stop()
    wait_until_idle(app, ctl)
    assert calls == [1]
    assert [t.text for t in store.load_turns(sid)] == ["ask", "authoritative partial"]
