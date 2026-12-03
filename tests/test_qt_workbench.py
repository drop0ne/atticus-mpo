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
