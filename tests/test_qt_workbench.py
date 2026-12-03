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
    for row in range(window.pane.sessions.count()):
        if window.pane.sessions.item(row).data(Qt.ItemDataRole.UserRole) == session_id:
            window.pane.sessions.setCurrentRow(row)
            return
    pytest.fail(f"missing session {session_id}")


class FakeTurns(QObject):
    auto_active = False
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
        window.pane.composer.setPlainText("keep this draft")
        select(window, first)
        assert window.session_config.active_pack_id == "bridge_critic"
        assert window.pane.composer.toPlainText() == ""
        assert "first history" in window.pane.history.toPlainText()
        assert "internal control" not in window.pane.history.toPlainText()

        window.pane.composer.setPlainText("send this")
        window.pane.send_button.click()
        assert window.turns.sent == [(ProviderName.OPENAI, "First objective", "send this")]
        assert "partial reply" in window.pane.preview.toPlainText()
        assert window.pane.composer.toPlainText() == ""
        assert not window.pane.sessions.isEnabled()
        select(window, other)
        assert window.service.session_id == first
        assert window.pane.sessions.currentItem().data(Qt.ItemDataRole.UserRole) == first
        window.create_session("should not be created", "")
        assert len(store.list_sessions()) == 2

        window.pane.filter.setText("first history")
        assert "send this" not in window.pane.history.toPlainText()
        destination = tmp_path / "first.md"
        window.export_markdown(destination)
        exported = destination.read_text(encoding="utf-8")
        assert "First objective" in exported
        assert "first history" in exported
        assert "send this" in exported
        assert all(text not in exported for text in ("internal control", "other history", "partial reply"))

        window.pane.stop_button.click()
        assert not window.pane.preview.toPlainText()
        assert window.pane.sessions.isEnabled()
        select(window, other)
        assert window.pane.composer.toPlainText() == "keep this draft"
        assert window.session_config.active_pack_id == ProgramSettings().active_pack_id
        assert window.pane.filter.text() == ""
        assert "other history" in window.pane.history.toPlainText()
        assert "send this" not in window.pane.history.toPlainText()
        window.close()
        assert window.turns.closed


def test_empty_store_and_new_session_persist(
    app, monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(qt_workbench, "ManualTurns", FakeTurns)
    database = tmp_path / "transcripts.db"
    with SqliteStore(database) as store:
        window = qt_workbench.QtWorkbench(store, ProgramSettings())
        assert not window.pane.send_button.isEnabled()
        window.create_session("Research", "Find an answer")
        created = window.service.session_id
        assert created and window.pane.send_button.isEnabled()
        assert window.session_config.objective == "Find an answer"
        window.close()
    with SqliteStore(database) as store:
        reopened = qt_workbench.QtWorkbench(store, ProgramSettings())
        assert reopened.service.session_id == created
        assert reopened.pane.objective.text() == "Find an answer"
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
            assert dialog.pages[ProviderName.OPENAI].connection.text() == ""
            dialog.pages[ProviderName.OLLAMA].enabled.setChecked(True)
            dialog.pages[ProviderName.OLLAMA].model.setCurrentText("local-model")
            dialog.pages[ProviderName.OLLAMA].prompt.setPlainText("Custom prompt")
            dialog.apply()
            return dialog.DialogCode.Rejected

        with patch.object(ProviderSettingsDialog, "exec", edit):
            window._edit_providers()
        assert window.pane.provider.findData("ollama") >= 0
        assert window.session_config.ollama_model == "local-model"
        assert window.session_config.ollama_system_prompt == "Custom prompt"
        assert window.session_config.objective == "Keep this objective"
        assert window.settings.openai_key is original.openai_key
        assert original.ollama_model == ""

        def cancel(dialog):
            dialog.pages[ProviderName.OLLAMA].model.setCurrentText("unused")
            return dialog.DialogCode.Rejected

        with patch.object(ProviderSettingsDialog, "exec", cancel):
            window._edit_providers()
        assert window.session_config.ollama_model == "local-model"
        window.close()


def test_step_preserves_rejected_draft_and_runs_command_locally(app, tmp_path):
    from dataclasses import replace

    with SqliteStore(tmp_path / "step.db") as store:
        window = qt_workbench.QtWorkbench(store, ProgramSettings(enabled_providers=()))
        assert not window.pane.step_button.isEnabled()
        window.create_session("Bridge", "Selected objective")
        sid = window.service.session_id
        window.pane.composer.setPlainText("keep this")
        window.pane.step_button.click()
        assert window.pane.composer.toPlainText() == "keep this"
        assert not store.load_turns(sid)
        window.pane.composer.setPlainText("/help")
        window.pane.step_button.click()
        assert window.pane.composer.toPlainText() == ""
        assert len(store.load_turns(sid)) == 2
        window._apply_settings(replace(window.settings, turn_policy="single"))
        assert not window.pane.step_button.isEnabled()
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
        window.pane.composer.setPlainText("other draft")
        select(window, first)
        window.pane.composer.setPlainText("question")
        window.pane.step_button.click()
        window.pane.step_button.click()
        select(window, second)
        assert window.service.session_id == first
        assert not window.pane.step_button.isEnabled()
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
        assert window.pane.composer.toPlainText() == "other draft"
        window.close()


def test_starter_editor_rejects_unconfigured_choice(app):
    from PySide6.QtWidgets import QWidget

    from ui.qt_provider_settings import ProviderSettingsDialog

    parent = QWidget()
    original = ProgramSettings()
    from services.settings_controller import SettingsController

    controller = SettingsController()
    dialog = ProviderSettingsDialog(original, parent, apply=controller.apply_native_draft,
                                    save=controller.apply_native_draft)
    dialog.execution.starter.setCurrentIndex(dialog.execution.starter.findData(ProviderName.OLLAMA.value))
    dialog.accept()
    assert dialog.result() != dialog.DialogCode.Accepted
    assert dialog.feedback.text()
    dialog.pages[ProviderName.OLLAMA].enabled.setChecked(True)
    dialog.pages[ProviderName.OLLAMA].model.setCurrentText("fixture")
    dialog.accept()
    assert dialog.result() == dialog.DialogCode.Accepted
    assert controller.settings.starter_provider == ProviderName.OLLAMA
    assert original.starter_provider == ProviderName.OPENAI


def test_menu_commands_share_shortcuts_and_button_availability(app, tmp_path, monkeypatch):
    from unittest.mock import Mock

    from core.types import APP_VERSION, FRAMEWORK_VERSION

    monkeypatch.setattr(qt_workbench, "ManualTurns", FakeTurns)
    about = Mock()
    monkeypatch.setattr(qt_workbench.QMessageBox, "about", about)
    with SqliteStore(tmp_path / "menu.db") as store:
        window = qt_workbench.QtWorkbench(store, ProgramSettings())
        window.show()
        app.processEvents()
        commands, pane = window.commands, window.pane
        actions = [action for menu in window.menuBar().actions() for action in menu.menu().actions()]
        assert {a.objectName() for a in actions} == {
            "session.new", "session.export", "app.quit", "transcript.find", "turn.send",
            "turn.step", "turn.auto", "turn.stop", "worker.launch", "settings.edit", "help.about",
        }
        assert all(a.shortcut().toString() for a in actions)
        assert pane.send_button.defaultAction() is commands["turn.send"]
        assert pane.step_button.defaultAction() is commands["turn.step"]
        assert pane.auto_button.defaultAction() is commands["turn.auto"]
        assert pane.export_button.defaultAction() is commands["session.export"]
        assert pane.new_button.defaultAction() is commands["session.new"]
        assert not commands["turn.send"].isEnabled()
        assert not commands["transcript.find"].isEnabled()
        assert APP_VERSION in window.windowTitle()
        commands["help.about"].trigger()
        assert APP_VERSION in about.call_args.args[-1]
        assert FRAMEWORK_VERSION in about.call_args.args[-1]
        window.create_session("Test", "Keep objective")
        pane.filter.setText("term")
        commands["transcript.find"].trigger()
        assert pane.filter.selectedText() == "term"
        pane.composer.setPlainText("Question")
        commands["turn.send"].trigger()
        assert window.turns.busy
        assert not pane.send_button.isEnabled()
        assert not pane.auto_button.isEnabled()
        assert not commands["settings.edit"].isEnabled()
        assert not commands["session.new"].isEnabled()
        assert commands["turn.stop"].isEnabled()
        commands["turn.stop"].trigger()
        assert commands["turn.send"].isEnabled()
        commands["app.quit"].trigger()
        assert window.turns.closed


def test_session_settings_projection_without_widgets(tmp_path):
    from dataclasses import replace

    from services.session_workspace import SessionWorkspace
    from services.settings_controller import SettingsController

    settings = SettingsController()
    with SqliteStore(tmp_path / "state.db") as store:
        first = store.new_session("Same name", "First", active_pack_id="bridge_critic")
        second = store.new_session("Same name", "Second")
        session = SessionWorkspace(store, settings)
        try:
            assert session.select(first, "") == ""
            settings.apply_native_draft(replace(settings.settings, max_output_tokens=77))
            session.refresh_settings()
            assert settings.settings.objective != "First"
            assert session.view.config.objective == "First"
            assert session.view.config.active_pack_id == "bridge_critic"
            assert session.view.config.max_output_tokens == 77
            assert session.select(second, "first draft") == ""
            assert session.view.config.objective == "Second"
            assert session.view.config.active_pack_id == settings.settings.active_pack_id
            assert session.select(first, "second draft") == "first draft"
        finally:
            session.conversation.close()


def test_auto_action_uses_session_config_locks_and_restores_controls(app, monkeypatch, tmp_path):
    from dataclasses import replace

    from PySide6.QtTest import QTest

    class FakeAuto(FakeTurns):
        def bridge_auto(self, cfg, text):
            self.sent.append((self.service.session_id, cfg, text))
            if text == "reject":
                raise ValueError("Rejected before dispatch")
            self.busy = True
            self.busy_changed.emit(True)
            self.status.emit("ollama · turn 1 of 3")

    monkeypatch.setattr(qt_workbench, "ManualTurns", FakeAuto)
    cfg = ProgramSettings(enabled_providers=("ollama",), starter_provider=ProviderName.OLLAMA,
                          ollama_model="fixture", max_bridge_turns=3)
    with SqliteStore(tmp_path / "auto-actions.db") as store:
        a = store.new_session("Same", "Objective A")
        b = store.new_session("Same", "Objective B")
        window = qt_workbench.QtWorkbench(store, cfg)
        window.show()
        window.activateWindow()
        app.processEvents()
        select(window, a)
        pane, commands = window.pane, window.commands
        assert "ollama" in pane.auto_hint.text() and "3" in pane.auto_hint.text()
        for policy in ("single", "critique"):
            window._apply_settings(replace(cfg, turn_policy=policy))
            assert not pane.auto_button.isEnabled()
        window._apply_settings(cfg)
        pane.composer.setPlainText("reject")
        pane.auto_button.click()
        assert pane.composer.toPlainText() == "reject" and not window.turns.busy
        assert "Rejected before dispatch" in window.statusBar().currentMessage()
        pane.composer.setPlainText("start")
        pane.composer.setFocus()
        QTest.keyClick(pane.composer, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier |
                       Qt.KeyboardModifier.ShiftModifier)
        app.processEvents()
        assert window.turns.sent[-1] == (a, replace(cfg, objective="Objective A"), "start")
        assert window.turns.busy and not pane.composer.toPlainText()
        for action in ("turn.send", "turn.step", "turn.auto", "session.new", "settings.edit"):
            assert not commands[action].isEnabled()
        assert commands["turn.stop"].isEnabled()
        assert window.statusBar().currentMessage() == "ollama · turn 1 of 3"
        select(window, b)
        assert window.service.session_id == a
        commands["turn.stop"].trigger()
        assert pane.auto_button.isEnabled() and pane.sessions.isEnabled()
        window.close()


def test_close_keeps_session_until_auto_stop_finishes(app, monkeypatch, tmp_path):
    class StoppingAuto(FakeTurns):
        stop_count = 0

        def stop(self):
            self.stop_count += 1

        def finish(self):
            self.auto_active = self.busy = False
            self.busy_changed.emit(False)

    monkeypatch.setattr(qt_workbench, "ManualTurns", StoppingAuto)
    with SqliteStore(tmp_path / "close-auto.db") as store:
        store.new_session("Close me", "")
        window = qt_workbench.QtWorkbench(store, ProgramSettings())
        window.show()
        window.turns.auto_active = window.turns.busy = True
        assert not window.close()
        assert not window.close()
        assert window.isVisible() and not window.turns.closed
        assert window.turns.stop_count == 1
        assert not window.pane.isEnabled() and not window.menuBar().isEnabled()
        window.turns.finish()
        app.processEvents()
        assert window.turns.closed and not window.isVisible()


def test_detached_worker_shares_execution_lock_and_drains_before_close(app, monkeypatch, tmp_path):
    class Workers(QObject):
        busy_changed = Signal(bool)
        status = Signal(str)
        changed = Signal()

        def __init__(self, workspace, parent):
            super().__init__(parent)
            self.workspace = workspace
            self.busy = False
            self.cancel_requests = 0
            self.launched = []

        def launch(self, cfg):
            self.launched.append((self.workspace.conversation.session_id, cfg.objective))
            self.busy = True
            self.busy_changed.emit(True)

        def request_shutdown(self):
            self.cancel_requests += int(self.busy)

    monkeypatch.setattr(qt_workbench, "ManualTurns", FakeTurns)
    monkeypatch.setattr(qt_workbench, "WorkerWindows", Workers)
    with SqliteStore(tmp_path / "workers.db") as store:
        window = qt_workbench.QtWorkbench(store, ProgramSettings())
        window.show()
        launch = window.commands["worker.launch"]
        assert not launch.isEnabled()
        window.create_session("Same", "Other objective")
        other = window.service.session_id
        window.create_session("Same", "Worker parent")
        parent = window.service.session_id
        window.pane.composer.setPlainText("stays in main")
        assert launch.isEnabled()
        window.turns.busy = True
        window.turns.busy_changed.emit(True)
        assert not launch.isEnabled()
        window._launch_worker()
        assert not window.workers.launched
        window.turns.busy = False
        window.turns.busy_changed.emit(False)
        launch.trigger()
        assert window.workers.launched == [(parent, "Worker parent")]
        assert window.pane.composer.toPlainText() == "stays in main"
        for key in ("worker.launch", "turn.send", "turn.step", "turn.auto", "turn.stop",
                    "session.new", "settings.edit"):
            assert not window.commands[key].isEnabled()
        for dispatch in (window._send, window._launch_worker):
            dispatch()
        select(window, other)
        assert window.service.session_id == parent
        assert not window.turns.sent and len(window.workers.launched) == 1
        assert not window.close() and not window.close()
        assert window.workers.cancel_requests == 1 and not window.turns.closed
        window.workers.busy = False
        window.workers.busy_changed.emit(False)
        app.processEvents()
        assert window.turns.closed and not window.isVisible()
