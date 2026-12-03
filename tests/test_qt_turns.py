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


@pytest.mark.parametrize("step", [False, True])
@pytest.mark.parametrize("emit_chunk", [False, True])
def test_authoritative_response_and_usage(console, monkeypatch, emit_chunk, step):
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
    if step:
        control.bridge_step(cfg, "follow-up")
    else:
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


@pytest.mark.parametrize("step", [False, True])
@pytest.mark.parametrize("action", ["stop", "close", "error"])
def test_partial_output_is_retained_once(console, monkeypatch, action, step):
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
    if step:
        control.bridge_step(replace(cfg, starter_provider=ProviderName.OLLAMA), "hello")
    else:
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


def test_bridge_continuation_rotates_after_reload(console, monkeypatch):
    app, turns, svc, store, sid = console
    cfg = ProgramSettings(openai_key=SecretStr("fixture"), anthropic_key=SecretStr("fixture"),
                          enabled_providers=("anthropic", "openai"), starter_provider=ProviderName.ANTHROPIC)
    requests = []

    def build(provider, config, seed):
        requests.append((provider, [t.speaker for t in seed]))

        def execute(**kwargs):
            return SessionTurnResult(success=True, provider=provider.value, model_id=config.model_for(provider),
                                     text=provider.value, input_tokens=3, output_tokens=2)
        return execute

    monkeypatch.setattr("ui.qt_turns.build_turn_adapter", build)
    with pytest.raises(ValueError, match="Enter"):
        turns.bridge_step(cfg, "")
    for draft in ("seed", "", ""):
        svc.load_session(sid)
        turns.bridge_step(cfg, draft)
        with pytest.raises(ValueError, match="current request"):
            turns.bridge_step(cfg, "duplicate")
        _wait_for(app, lambda: not turns.busy)
    assert [p for p, _ in requests] == [ProviderName.ANTHROPIC, ProviderName.OPENAI, ProviderName.ANTHROPIC]
    assert requests[-1][1] == [Speaker.USER, Speaker.ANTHROPIC, Speaker.OPENAI]
    assert [t.text for t in store.load_turns(sid)] == ["seed", "anthropic", "openai", "anthropic"]
    assert store.get_session(sid).total_input_tokens == 9


@pytest.mark.parametrize("changes", [
    {"enabled_providers": ()}, {"starter_provider": ProviderName.GEMINI},
    {"openai_model": ""}, {"openai_key": SecretStr(" ")},
    {"enabled_providers": ("ollama",), "starter_provider": ProviderName.OLLAMA, "ollama_endpoint": " "},
    {"max_spend_usd": 0}, {"max_spend_usd": float("nan")},
    {"max_spend_usd": 1, "openai_model": "unknown-fixture"}, {"turn_policy": "single"},
])
def test_bridge_rejections_are_side_effect_free(console, monkeypatch, changes):
    _, turns, _, store, sid = console
    factory = Mock()
    monkeypatch.setattr("ui.qt_turns.build_turn_adapter", factory)
    with pytest.raises(ValueError):
        turns.bridge_step(replace(ProgramSettings(openai_key=SecretStr("fixture")), **changes), "draft")
    assert not store.load_turns(sid)
    assert not turns.busy
    factory.assert_not_called()


def test_bridge_commands_and_start_failure(console, monkeypatch):
    _, turns, _, store, sid = console
    factory = Mock(side_effect=RuntimeError("fixture startup failure"))
    monkeypatch.setattr("ui.qt_turns.build_turn_adapter", factory)
    turns.bridge_step(ProgramSettings(enabled_providers=()), "/help")
    factory.assert_not_called()
    messages = []
    turns.status.connect(messages.append)
    turns.bridge_step(ProgramSettings(openai_key=SecretStr("fixture")), "one draft")
    assert "fixture startup failure" in messages[-1]
    assert not turns.busy
    assert [t.speaker for t in store.load_turns(sid)] == [Speaker.USER, Speaker.SYSTEM, Speaker.USER]
    factory.assert_called_once()
