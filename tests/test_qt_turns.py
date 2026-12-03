"""Offline integration of the native Qt controller with WorkerSession and SQLite."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import replace
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets", reason="Qt desktop extra required")
from PySide6.QtWidgets import QApplication

from core.session_executor import SessionTurnResult
from core.types import ProgramSettings, ProviderName, SecretStr, Speaker
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from ui.qt_turns import ManualTurns


@pytest.fixture
def console(tmp_path):
    app = QApplication.instance() or QApplication([])
    with SqliteStore(tmp_path / "sessions.db") as store:
        svc = ConversationService(store)
        sid = svc.new_session("Qt")
        transcript = TranscriptManager(svc)
        control = ManualTurns(svc, transcript, store)
        try:
            yield app, control, svc, store, sid
        finally:
            control.close()
            svc.close()


def _wait_for(app, predicate):
    deadline = time.monotonic() + 5
    while not predicate() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    assert predicate()


@pytest.mark.parametrize("emit_chunk", [False, True])
def test_authoritative_response_and_usage(console, monkeypatch, emit_chunk):
    app, control, svc, store, sid = console
    svc.finalize_stream_turn(ProviderName.ANTHROPIC, "old reply", 8)
    store.update_session_usage(sid, total_tokens=8, total_input_tokens=1, total_output_tokens=8,
                               total_cost_usd=1.2, total_tts_cost_usd=0.2, total_tts_input_tokens=3)
    cfg = ProgramSettings(openai_key=SecretStr("test"))

    def execute(*, on_chunk, **_):
        if emit_chunk:
            on_chunk("preview fragment")
        return SessionTurnResult(success=True, provider="openai", model_id=cfg.openai_model,
                                 text="authoritative text", input_tokens=4, output_tokens=2)

    factory = Mock(return_value=execute)
    monkeypatch.setattr("ui.qt_turns.build_turn_adapter", factory)
    control.send(ProviderName.OPENAI, cfg, "follow-up")
    _wait_for(app, lambda: not control.busy)
    seed = factory.call_args.args[2]
    assert [turn.speaker for turn in seed] == [Speaker.ANTHROPIC, Speaker.USER]
    assert [turn.text for turn in store.load_turns(sid)] == ["old reply", "follow-up", "authoritative text"]
    info = store.get_session(sid)
    assert (info.total_tokens, info.total_input_tokens, info.total_output_tokens) == (10, 5, 10)
    assert (info.total_tts_cost_usd, info.total_tts_input_tokens) == (0.2, 3)
    assert info.total_cost_usd > 1.2


def test_local_command_and_validation_do_not_dispatch(console, monkeypatch):
    _, control, _, store, sid = console
    factory = Mock()
    monkeypatch.setattr("ui.qt_turns.build_turn_adapter", factory)
    cfg = ProgramSettings()
    control.send(ProviderName.OPENAI, cfg, "/help")
    with pytest.raises(ValueError, match="API key"):
        control.send(ProviderName.OPENAI, cfg, "prompt")
    with pytest.raises(ValueError, match="spend limit"):
        control.send(ProviderName.OPENAI, replace(cfg, openai_key=SecretStr("test"), max_spend_usd=0), "prompt")
    with pytest.raises(ValueError, match="Enable"):
        control.send(ProviderName.OLLAMA, cfg, "prompt")
    assert len(store.load_turns(sid)) == 2
    assert store.load_turns(sid)[-1].text.startswith("[CMD]")
    factory.assert_not_called()


@pytest.mark.parametrize("action", ["stop", "close", "error"])
def test_partial_output_is_retained_once(console, monkeypatch, action):
    app, control, _, store, sid = console
    emitted = threading.Event()
    statuses = []
    control.status.connect(statuses.append)

    def execute(*, on_chunk, stop_event, **_):
        on_chunk("partial text")
        emitted.set()
        if action == "error":
            return SessionTurnResult(success=False, error="fixture failure")
        stop_event.wait(5)
        return SessionTurnResult(success=False, cancelled=True)

    cfg = ProgramSettings(enabled_providers=("ollama",), ollama_model="local-test")
    monkeypatch.setattr("ui.qt_turns.build_turn_adapter", Mock(return_value=execute))
    control.send(ProviderName.OLLAMA, cfg, "hello")
    assert emitted.wait(3)
    if action == "close":
        control.close()
    elif action == "stop":
        with pytest.raises(ValueError, match="current request"):
            control.send(ProviderName.OLLAMA, cfg, "duplicate")
        control.stop()
    _wait_for(app, lambda: not control.busy)
    assert [turn.text for turn in store.load_turns(sid)] == ["hello", "partial text"]
    assert "Partial response retained" in statuses[-1]
    if action == "error":
        assert "fixture failure" in statuses[-1]
