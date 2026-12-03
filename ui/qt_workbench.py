"""PySide6 desktop workbench for saved conversations and provider turns."""
from __future__ import annotations

import sqlite3
import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QSaveFile, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QLineEdit,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
)

from core.errors import WorkbenchError
from core.trace_context import bind_trace
from core.types import APP_VERSION, FRAMEWORK_VERSION, ProgramSettings, ProviderName
from persistence.path_migration import ensure_atticus_dir
from persistence.sqlite_store import SqliteStore
from services.bridge_run import ordered_bridge_participants
from services.orchestrator import TurnPolicy
from services.session_workspace import SessionWorkspace
from services.settings_controller import SettingsController
from services.transcript_export import TranscriptExportService
from ui.qt_actions import WorkbenchActions
from ui.qt_conversation import ConversationPane
from ui.qt_provider_settings import ProviderSettingsDialog
from ui.qt_turns import ManualTurns
from ui.qt_worker_windows import WorkerWindows


class QtWorkbench(QMainWindow):
    def __init__(self, store: SqliteStore | SessionWorkspace, config: ProgramSettings | None = None) -> None:
        super().__init__()
        # Embedded callers may supply defaults. Production supplies the fully
        # composed session and its long-lived persistence controller from main().
        if isinstance(store, SessionWorkspace):
            self.workspace = store
        else:
            settings = SettingsController()
            if config is not None:
                settings.update(config)
            self.workspace = SessionWorkspace(store, settings)
        self.store = self.workspace.store
        self.service = self.workspace.conversation
        self.transcript = self.workspace.transcript
        self.turns = ManualTurns(self.service, self.transcript, self.store, self)
        self.workers = WorkerWindows(self.workspace, self)
        self._closed = False
        self._close_pending = False
        self.setWindowTitle(f"ATTICUS {APP_VERSION} — Multi-Provider Orchestrator")
        self.resize(1040, 740)
        self.commands = WorkbenchActions(self, {
            "session.new": self._new_session, "session.export": self._export,
            "app.quit": self.close, "transcript.find": self._focus_filter,
            "turn.send": self._send,
            "turn.step": lambda: self._run_bridge(self.turns.bridge_step),
            "turn.auto": lambda: self._run_bridge(self.turns.bridge_auto),
            "worker.launch": self._launch_worker,
            "turn.stop": self.turns.stop, "settings.edit": self._edit_providers,
            "help.about": self._about,
        })
        self.pane = ConversationPane(self.commands)
        self.setCentralWidget(self.pane)
        self._populate_providers(self.settings.starter_provider.value)
        self.pane.sessions.currentRowChanged.connect(self._select_session)
        self.pane.filter.textChanged.connect(self._apply_filter)
        self.turns.changed.connect(self._render)
        self.turns.status.connect(self.statusBar().showMessage)
        self.turns.busy_changed.connect(self._sync_controls)
        self.workers.busy_changed.connect(self._sync_controls)
        self.workers.status.connect(self.statusBar().showMessage)
        self.workers.changed.connect(self._render)

        self._reload_sessions()
        if self.pane.sessions.count():
            self.pane.sessions.setCurrentRow(0)
        else:
            self.statusBar().showMessage("Create a session to begin.")
        self._sync_controls()

    @property
    def settings(self) -> ProgramSettings:
        return self.workspace.settings.settings

    @property
    def session_config(self) -> ProgramSettings:
        return self.workspace.view.config

    @property
    def _execution_locked(self) -> bool:
        return self._close_pending or self.turns.busy or self.workers.busy

    def _about(self) -> None:
        QMessageBox.about(self, "About ATTICUS",
                          f"ATTICUS Multi-Provider Orchestrator {APP_VERSION}\nFramework: {FRAMEWORK_VERSION}")

    def _focus_filter(self) -> None:
        self.pane.filter.setFocus()
        self.pane.filter.selectAll()

    def _populate_providers(self, selected: str | None) -> None:
        self.pane.provider.clear()
        for provider in ProviderName:
            if provider.value in self.settings.enabled_providers:
                model = self.settings.model_for(provider) or "no model configured"
                self.pane.provider.addItem(f"{provider.value} · {model}", provider.value)
        index = self.pane.provider.findData(selected)
        if index >= 0:
            self.pane.provider.setCurrentIndex(index)

    def _edit_providers(self) -> None:
        if self._execution_locked:
            return
        dialog = ProviderSettingsDialog(
            self.settings, self, apply=self._apply_settings, save=self._save_settings,
        )
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _apply_settings(self, draft: ProgramSettings) -> None:
        self.workspace.settings.apply_native_draft(draft)
        self._refresh_settings()

    def _save_settings(self, draft: ProgramSettings) -> None:
        self.workspace.settings.save_native_draft(draft)
        self._refresh_settings()

    def _refresh_settings(self) -> None:
        self.workspace.refresh_settings()
        self._populate_providers(self.pane.provider.currentData())
        self._sync_controls()

    def _reload_sessions(self, select: str | None = None) -> None:
        sessions = self.store.list_sessions()
        with QSignalBlocker(self.pane.sessions):
            self.pane.sessions.clear()
            for session in sessions:
                item = QListWidgetItem(session.name)
                item.setData(Qt.ItemDataRole.UserRole, session.id)
                self.pane.sessions.addItem(item)
                if session.id == select:
                    self.pane.sessions.setCurrentItem(item)

    def _new_session(self) -> None:
        if self._execution_locked:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("New session")
        form = QFormLayout(dialog)
        name = QLineEdit()
        objective = QPlainTextEdit(self.settings.objective)
        form.addRow("Name", name)
        form.addRow("Objective", objective)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(False)
        name.textChanged.connect(lambda value: ok.setEnabled(bool(value.strip())))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.create_session(name.text().strip(), objective.toPlainText().strip())

    def create_session(self, name: str, objective: str) -> None:
        if self._execution_locked or not name.strip():
            return
        try:
            with bind_trace(actor="operator"):
                sid = self.store.new_session(
                    name.strip(), objective, active_pack_id=self.settings.active_pack_id
                )
                self._reload_sessions(select=sid)
                self._select_session(self.pane.sessions.currentRow())
        except (sqlite3.Error, WorkbenchError) as exc:
            self.statusBar().showMessage(f"Could not create session: {exc}")

    def _select_session(self, row: int) -> None:
        item = self.pane.sessions.item(row)
        if not item:
            return
        if self._execution_locked:
            # Queued/programmatic selection changes must also leave the
            # highlighted row on the conversation that will receive the reply.
            with QSignalBlocker(self.pane.sessions):
                for index in range(self.pane.sessions.count()):
                    if self.pane.sessions.item(index).data(Qt.ItemDataRole.UserRole) == self.service.session_id:
                        self.pane.sessions.setCurrentRow(index)
                        break
            return
        target = str(item.data(Qt.ItemDataRole.UserRole))
        previous = self.service.session_id
        if previous == target:
            return
        try:
            draft = self.workspace.select(target, self.pane.composer.toPlainText())
        except (sqlite3.Error, WorkbenchError, ValueError) as exc:
            self._reload_sessions(select=previous)
            self.statusBar().showMessage(f"Could not open session: {exc}")
            return
        self.pane.composer.setPlainText(draft)
        self.pane.objective.setText(self.session_config.objective)
        with QSignalBlocker(self.pane.filter):
            self.pane.filter.clear()
        self._render(force=True)
        self._sync_controls()
        self.statusBar().showMessage(self.workspace.view.status)

    def _sync_controls(self) -> None:
        if self._close_pending:
            if not self.turns.busy and not self.workers.busy:
                QTimer.singleShot(0, self.close)
            return
        active = self.service.session_id is not None
        busy = self._execution_locked
        self.pane.sessions.setEnabled(not busy)
        self.pane.filter.setEnabled(active)
        self.pane.provider.setEnabled(active and not busy)
        self.pane.composer.setEnabled(active and not busy)
        bridge = self.session_config.turn_policy != TurnPolicy.SINGLE
        auto = self.session_config.turn_policy == TurnPolicy.BRIDGE
        self.commands.refresh(
            active=active, main_busy=self.turns.busy, worker_busy=self.workers.busy,
            provider=self.pane.provider.count() > 0, bridge=bridge, auto=auto,
        )
        auto_hint = ""
        if active and auto:
            try:
                participants = ordered_bridge_participants(self.session_config)
                order = " → ".join(p.value for p in participants)
                auto_hint = f"Bridge Auto: {order} · up to {self.session_config.max_bridge_turns} turns"
            except ValueError as exc:
                auto_hint = f"Bridge Auto: {exc}"
        self.pane.auto_hint.setText(auto_hint)
        self.pane.auto_hint.setVisible(bool(auto_hint))
        hint = ""
        if active and bridge:
            try:
                next_provider = self.turns.next_bridge_provider(self.session_config)
                hint = f"Starter: {self.session_config.starter_provider} · Next: {next_provider.value}"
            except ValueError as exc:
                hint = str(exc)
        self.pane.step_hint.setText(hint)

    def _apply_filter(self) -> None:
        self._render(force=True)

    def _render(self, *, force: bool = False) -> None:
        self.pane.render_transcript(self.transcript.get_renderable_turns(), streaming=self.transcript.is_streaming, force=force)

    def _run_bridge(self, dispatch: Callable[[ProgramSettings, str], None]) -> None:
        if not self.service.session_id or self._execution_locked:
            return
        try:
            dispatch(self.session_config, self.pane.composer.toPlainText())
        except (ValueError, RuntimeError, WorkbenchError, sqlite3.Error) as exc:
            self.statusBar().showMessage(str(exc))
            return
        self.pane.composer.clear()

    def _launch_worker(self) -> None:
        if not self.service.session_id or self._execution_locked:
            return
        try:
            self.workers.launch(self.session_config)
        except (ValueError, RuntimeError, WorkbenchError, sqlite3.Error) as exc:
            self.statusBar().showMessage(f"Could not launch worker: {exc}")

    def _send(self) -> None:
        provider = self.pane.provider.currentData()
        if not provider or not self.service.session_id or self._execution_locked:
            return
        try:
            self.turns.send(ProviderName(provider), self.session_config, self.pane.composer.toPlainText())
        except (ValueError, RuntimeError, WorkbenchError, sqlite3.Error) as exc:
            self.statusBar().showMessage(str(exc))
            return
        self.pane.composer.clear()

    def _export(self) -> None:
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export saved transcript", "transcript.md", "Markdown (*.md)"
        )
        if filename:
            try:
                self.export_markdown(Path(filename))
            except (OSError, WorkbenchError, sqlite3.Error) as exc:
                self.statusBar().showMessage(f"Could not export: {exc}")
                return
            self.statusBar().showMessage(f"Exported to {filename}")

    def export_markdown(self, path: Path) -> None:
        session_id = self.service.session_id
        if session_id is None:
            raise ValueError("Select a session first.")
        with bind_trace(session_id=session_id, actor="operator"):
            # SQLite LIMIT -1 requests the whole persisted session, beyond the
            # in-memory transcript cap. Display filters never truncate exports.
            turns = self.store.load_turns(session_id, limit=-1)
            document = TranscriptExportService().to_markdown(turns, self.session_config.objective)
            target = QSaveFile(str(path))
            if not target.open(QSaveFile.OpenModeFlag.WriteOnly):
                raise OSError(target.errorString())
            content = document.encode("utf-8")
            if target.write(content) != len(content) or not target.commit():
                raise OSError(target.errorString())
            self.store.audit.record(
                action="transcript.export_markdown", target_type="transcript", target_id=session_id
            )

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.turns.auto_active or self.workers.busy:
            # Keep the store and Qt event loop alive to record the last partial
            # or terminal response before closing the selected session.
            event.ignore()
            if not self._close_pending:
                self._close_pending = True
                self.menuBar().setEnabled(False)
                self.pane.setEnabled(False)
                if self.turns.auto_active:
                    self.turns.stop()
                self.workers.request_shutdown()
            return
        if not self._closed:
            self._closed = True
            self.workers.request_shutdown()
            self.turns.close()
            self.service.close()
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("ATTICUS")
    try:
        path = ensure_atticus_dir() / "transcripts.db"
        with SqliteStore(path) as store:
            settings = SettingsController()
            settings.load()
            window = QtWorkbench(SessionWorkspace(store, settings))
            window.show()
            try:
                return app.exec()
            finally:
                window.close()
    except (OSError, sqlite3.Error, WorkbenchError) as exc:
        QMessageBox.critical(None, "ATTICUS startup", str(exc))
        return 1
