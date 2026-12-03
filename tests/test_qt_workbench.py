"""Native widget regressions for session isolation and operator-visible transcripts."""
from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from core.types import ProgramSettings, ProviderName, Role, Speaker, Turn
from persistence.sqlite_store import SqliteStore

pytest.importorskip("PySide6")
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication

from ui import qt_workbench


@pytest.fixture(scope="module")
def app() -> Iterator[QApplication]:
    previous = os.environ.get("QT_QPA_PLATFORM")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    application = QApplication.instance() or QApplication([])
    yield application
    if previous is None:
        os.environ.pop("QT_QPA_PLATFORM", None)


def select(window: qt_workbench.QtWorkbench, session_id: str) -> None:
    for row in range(window.sessions.count()):
        if window.sessions.item(row).data(Qt.ItemDataRole.UserRole) == session_id:
            window.sessions.setCurrentRow(row)
            return
    pytest.fail(f"missing session {session_id}")


class FakeTurns(QObject):
    status = Signal(str)
    changed = Signal()
    busy_changed = Signal(bool)

    def __init__(self, service, transcript, store, parent):
        super().__init__(parent)
        self.service = service
        self.transcript = transcript
        self.busy = False
        self.closed = False
        self.sent = []

    def next_bridge_provider(self, config):
        return config.starter_provider

    def send(self, provider, config, text):
        self.sent.append((provider, config.objective, text))
        self.service.add_user_turn(text)
        self.transcript.begin_stream(provider)
        self.transcript.append_chunk("partial reply")
        self.busy = True
        self.busy_changed.emit(True)
        self.changed.emit()

    def stop(self):
        self.transcript.cancel_stream()
        self.busy = False
        self.busy_changed.emit(False)
        self.changed.emit()

    def close(self):
        self.closed = True
        self.stop()


def test_switch_send_stop_and_export_use_selected_session(
    app, monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(qt_workbench, "ManualTurns", FakeTurns)
    with SqliteStore(tmp_path / "transcripts.db") as store:
        first = store.new_session("Duplicate name", "First objective", active_pack_id="bridge_critic")
        other = store.new_session("Duplicate name", "Other objective")
        store.append_turn(first, Turn(Speaker.USER, Role.USER, "first history"))
        store.append_turn(first, Turn(Speaker.SYSTEM, Role.SYSTEM, "internal control", visibility="internal"))
        store.append_turn(other, Turn(Speaker.USER, Role.USER, "other history"))
        window = qt_workbench.QtWorkbench(store, ProgramSettings())
        select(window, other)
        window.composer.setPlainText("keep this draft")
        select(window, first)
        assert window.session_config.active_pack_id == "bridge_critic"
        assert window.composer.toPlainText() == ""
        assert "first history" in window.history.toPlainText()
        assert "internal control" not in window.history.toPlainText()

        window.composer.setPlainText("send this")
        window.send_button.click()
        assert window.turns.sent == [(ProviderName.OPENAI, "First objective", "send this")]
        assert "partial reply" in window.preview.toPlainText()
        assert window.composer.toPlainText() == ""
        assert not window.sessions.isEnabled()
        select(window, other)
        assert window.service.session_id == first
        assert window.sessions.currentItem().data(Qt.ItemDataRole.UserRole) == first
        window.create_session("should not be created", "")
        assert len(store.list_sessions()) == 2

        window.filter.setText("first history")
        assert "send this" not in window.history.toPlainText()
        destination = tmp_path / "first.md"
        window.export_markdown(destination)
        exported = destination.read_text(encoding="utf-8")
        assert "First objective" in exported
        assert "first history" in exported
        assert "send this" in exported
        assert all(text not in exported for text in ("internal control", "other history", "partial reply"))

        window.stop_button.click()
        assert not window.preview.toPlainText()
        assert window.sessions.isEnabled()
        select(window, other)
        assert window.composer.toPlainText() == "keep this draft"
        assert window.session_config.active_pack_id == ProgramSettings().active_pack_id
        assert window.filter.text() == ""
        assert "other history" in window.history.toPlainText()
        assert "send this" not in window.history.toPlainText()
        window.close()
        assert window.turns.closed


def test_empty_store_and_new_session_persist(
    app, monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(qt_workbench, "ManualTurns", FakeTurns)
    database = tmp_path / "transcripts.db"
    with SqliteStore(database) as store:
        window = qt_workbench.QtWorkbench(store, ProgramSettings())
        assert not window.send_button.isEnabled()
        window.create_session("Research", "Find an answer")
        created = window.service.session_id
        assert created and window.send_button.isEnabled()
        assert window.session_config.objective == "Find an answer"
        window.close()
    with SqliteStore(database) as store:
        reopened = qt_workbench.QtWorkbench(store, ProgramSettings())
        assert reopened.service.session_id == created
        assert reopened.objective.text() == "Find an answer"
        reopened.close()


def test_provider_editor_preserves_secret_and_session_on_accept_and_cancel(app, tmp_path):
    from unittest.mock import patch

    from core.types import SecretStr
    from ui.qt_provider_settings import ProviderSettingsDialog

    original = ProgramSettings(openai_key=SecretStr("fixture-key"))
    with SqliteStore(tmp_path / "transcripts.db") as store:
        window = qt_workbench.QtWorkbench(store, original)
        window.create_session("Provider setup", "Keep this objective")

        def edit(dialog):
            assert dialog.credentials[ProviderName.OPENAI].text() == ""
            dialog.enabled[ProviderName.OLLAMA].setChecked(True)
            dialog.models[ProviderName.OLLAMA].setCurrentText("local-model")
            dialog.prompts[ProviderName.OLLAMA].setPlainText("Custom prompt")
            return dialog.DialogCode.Accepted

        with patch.object(ProviderSettingsDialog, "exec", edit):
            window._edit_providers()
        assert window.provider.findData("ollama") >= 0
        assert window.session_config.ollama_model == "local-model"
        assert window.session_config.ollama_system_prompt == "Custom prompt"
        assert window.session_config.objective == "Keep this objective"
        assert window.settings.openai_key is original.openai_key
        assert original.ollama_model == ""

        def cancel(dialog):
            dialog.models[ProviderName.OLLAMA].setCurrentText("unused")
            return dialog.DialogCode.Rejected

        with patch.object(ProviderSettingsDialog, "exec", cancel):
            window._edit_providers()
        assert window.session_config.ollama_model == "local-model"
        window.close()


def test_step_preserves_rejected_draft_and_runs_command_locally(app, tmp_path):
    from dataclasses import replace

    with SqliteStore(tmp_path / "step.db") as store:
        window = qt_workbench.QtWorkbench(store, ProgramSettings(enabled_providers=()))
        assert not window.step_button.isEnabled()
        window.create_session("Bridge", "Selected objective")
        sid = window.service.session_id
        window.composer.setPlainText("keep this")
        window.step_button.click()
        assert window.composer.toPlainText() == "keep this"
        assert not store.load_turns(sid)
        window.composer.setPlainText("/help")
        window.step_button.click()
        assert window.composer.toPlainText() == ""
        assert len(store.load_turns(sid)) == 2
        window.session_config = replace(window.session_config, turn_policy="single")
        window._sync_controls()
        assert not window.step_button.isEnabled()
        window.close()


def test_step_uses_selected_session_objective_and_locks_selection(app, tmp_path, monkeypatch):
    import time
    from unittest.mock import Mock

    from core.session_executor import SessionTurnResult
    from core.types import SecretStr

    execute = Mock(return_value=SessionTurnResult(success=True, provider="openai", model_id="fixture",
                                                  text="response", input_tokens=3, output_tokens=2))
    build = Mock(return_value=execute)
    monkeypatch.setattr("ui.qt_turns.build_turn_adapter", build)
    cfg = ProgramSettings(openai_key=SecretStr("fixture"))
    with SqliteStore(tmp_path / "sessions.db") as store:
        first = store.new_session("Duplicate", "First objective")
        second = store.new_session("Duplicate", "Second objective")
        window = qt_workbench.QtWorkbench(store, cfg)
        select(window, second)
        window.composer.setPlainText("other draft")
        select(window, first)
        window.composer.setPlainText("question")
        window.step_button.click()
        window.step_button.click()
        select(window, second)
        assert window.service.session_id == first
        assert not window.step_button.isEnabled()
        deadline = time.monotonic() + 5
        while window.turns.busy and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.005)
        assert not window.turns.busy
        build.assert_called_once()
        assert build.call_args.args[1].objective == "First objective"
        assert [t.text for t in store.load_turns(first)] == ["question", "response"]
        assert not store.load_turns(second)
        assert store.get_session(second).total_input_tokens == 0
        select(window, second)
        assert window.composer.toPlainText() == "other draft"
        window.close()


def test_starter_editor_rejects_unconfigured_choice(app):
    from PySide6.QtWidgets import QWidget

    from ui.qt_provider_settings import ProviderSettingsDialog

    parent = QWidget()
    original = ProgramSettings()
    dialog = ProviderSettingsDialog(original, parent)
    dialog.starter.setCurrentIndex(dialog.starter.findData(ProviderName.OLLAMA.value))
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert dialog.validation.text()
    dialog.enabled[ProviderName.OLLAMA].setChecked(True)
    dialog.models[ProviderName.OLLAMA].setCurrentText("fixture")
    dialog.accept()
    assert dialog.result() == dialog.DialogCode.Accepted
    assert dialog.apply_to(original).starter_provider == ProviderName.OLLAMA
    assert original.starter_provider == ProviderName.OPENAI
