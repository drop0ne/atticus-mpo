"""PySide6 desktop workbench for saved conversations and manual provider turns."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from PySide6.QtCore import QSaveFile, QSignalBlocker, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.errors import WorkbenchError
from core.trace_context import bind_trace
from core.types import APP_VERSION, ProgramSettings, ProviderName, Turn
from persistence.path_migration import ensure_atticus_dir
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.formatting import format_transcript, format_transcript_turn
from services.settings_controller import SettingsController
from services.transcript_export import TranscriptExportService
from services.transcript_manager import TranscriptManager
from services.viewmodel import WorkbenchViewModel
from ui.qt_provider_settings import ProviderSettingsDialog
from ui.qt_turns import ManualTurns


class QtWorkbench(QMainWindow):
    def __init__(self, store: SqliteStore, config: ProgramSettings) -> None:
        super().__init__()
        self.store = store
        self.settings = config
        self.session_config = config
        self.service = ConversationService(store)
        self.transcript = TranscriptManager(self.service)
        self.turns = ManualTurns(self.service, self.transcript, store, self)
        self._drafts: dict[str, str] = {}
        self._shown_turns: list[Turn] = []
        self._closed = False

        self.setWindowTitle(f"ATTICUS {APP_VERSION} — Multi-Provider Orchestrator")
        self.resize(1040, 740)

        splitter = QSplitter()
        self.setCentralWidget(splitter)
        sidebar = QWidget()
        side = QVBoxLayout(sidebar)
        side.addWidget(QLabel("Sessions"))
        self.sessions = QListWidget()
        self.sessions.setAccessibleName("Saved sessions")
        side.addWidget(self.sessions)
        self.new_button = QPushButton("New session…")
        side.addWidget(self.new_button)
        splitter.addWidget(sidebar)

        detail = QWidget()
        panel = QVBoxLayout(detail)
        self.objective = QLabel()
        self.objective.setWordWrap(True)
        self.objective.setTextFormat(Qt.TextFormat.PlainText)
        self.objective.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        panel.addWidget(self.objective)

        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("Provider"))
        self.provider = QComboBox()
        self.provider.setAccessibleName("Provider")
        self._populate_providers(config.starter_provider.value)
        toolbar.addWidget(self.provider)
        self.filter = QLineEdit()
        self.filter.setAccessibleName("Filter transcript")
        self.filter.setPlaceholderText("Filter transcript")
        self.filter.setClearButtonEnabled(True)
        toolbar.addWidget(self.filter)
        self.export_button = QPushButton("Export Markdown…")
        self.export_button.setToolTip("Export all saved, visible turns in this session")
        toolbar.addWidget(self.export_button)
        panel.addLayout(toolbar)

        self.history = QPlainTextEdit()
        self.history.setReadOnly(True)
        self.history.setAccessibleName("Conversation transcript")
        panel.addWidget(self.history, 4)

        # Keep transient output separate so a stream never rewrites a selection
        # in the committed transcript or becomes eligible for export.
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("Streaming response")
        self.preview.hide()
        panel.addWidget(self.preview, 1)

        self.composer = QPlainTextEdit()
        self.composer.setAccessibleName("Message")
        self.composer.setPlaceholderText("Message")
        panel.addWidget(self.composer, 1)

        actions = QHBoxLayout()
        actions.addStretch()
        self.stop_button = QPushButton("Stop")
        self.step_button = QPushButton("Bridge Step")
        self.step_hint = QLabel()
        actions.addWidget(self.step_hint)
        actions.addWidget(self.step_button)
        self.send_button = QPushButton("Send")
        actions.addWidget(self.stop_button)
        actions.addWidget(self.send_button)
        panel.addLayout(actions)
        splitter.addWidget(detail)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([230, 810])

        self.provider_settings = self.menuBar().addAction("Provider settings…")
        self.provider_settings.triggered.connect(self._edit_providers)
        self.new_button.clicked.connect(self._new_session)
        self.sessions.currentRowChanged.connect(self._select_session)
        self.filter.textChanged.connect(self._apply_filter)
        self.export_button.clicked.connect(self._export)
        self.send_button.clicked.connect(self._send)
        self.step_button.clicked.connect(self._bridge_step)
        self.stop_button.clicked.connect(self.turns.stop)
        self.turns.changed.connect(self._render)
        self.turns.status.connect(self.statusBar().showMessage)
        self.turns.busy_changed.connect(self._sync_controls)

        self._reload_sessions()
        if self.sessions.count():
            self.sessions.setCurrentRow(0)
        else:
            self.statusBar().showMessage("Create a session to begin.")
        self._sync_controls()

    def _populate_providers(self, selected: str | None) -> None:
        self.provider.clear()
        for provider in ProviderName:
            if provider.value in self.settings.enabled_providers:
                model = self.settings.model_for(provider) or "no model configured"
                self.provider.addItem(f"{provider.value} · {model}", provider.value)
        index = self.provider.findData(selected)
        if index >= 0:
            self.provider.setCurrentIndex(index)

    def _edit_providers(self) -> None:
        if self.turns.busy:
            return
        dialog = ProviderSettingsDialog(self.settings, self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                selected = self.provider.currentData()
                self.settings = dialog.apply_to(self.settings)
                # Preserve the current session's objective and memory pack.
                self.session_config = dialog.apply_to(self.session_config)
                self._populate_providers(selected)
                self._sync_controls()
        finally:
            dialog.deleteLater()

    def _reload_sessions(self, select: str | None = None) -> None:
        sessions = self.store.list_sessions()
        with QSignalBlocker(self.sessions):
            self.sessions.clear()
            for session in sessions:
                item = QListWidgetItem(session.name)
                item.setData(Qt.ItemDataRole.UserRole, session.id)
                self.sessions.addItem(item)
                if session.id == select:
                    self.sessions.setCurrentItem(item)

    def _new_session(self) -> None:
        if self.turns.busy:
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
        if self.turns.busy or not name.strip():
            return
        try:
            with bind_trace(actor="operator"):
                sid = self.store.new_session(
                    name.strip(), objective, active_pack_id=self.settings.active_pack_id
                )
                self._reload_sessions(select=sid)
                self._select_session(self.sessions.currentRow())
        except (sqlite3.Error, WorkbenchError) as exc:
            self.statusBar().showMessage(f"Could not create session: {exc}")

    def _select_session(self, row: int) -> None:
        item = self.sessions.item(row)
        if not item:
            return
        if self.turns.busy:
            # Queued/programmatic selection changes must also leave the
            # highlighted row on the conversation that will receive the reply.
            with QSignalBlocker(self.sessions):
                for index in range(self.sessions.count()):
                    if self.sessions.item(index).data(Qt.ItemDataRole.UserRole) == self.service.session_id:
                        self.sessions.setCurrentRow(index)
                        break
            return
        target = str(item.data(Qt.ItemDataRole.UserRole))
        previous = self.service.session_id
        if previous == target:
            return
        try:
            session = self.store.get_session(target)
            if session is None:
                raise ValueError("Session no longer exists.")
            with bind_trace(session_id=target, actor="operator"):
                turns = self.service.load_session(target)
        except (sqlite3.Error, WorkbenchError, ValueError) as exc:
            self._reload_sessions(select=previous)
            self.statusBar().showMessage(f"Could not open session: {exc}")
            return
        if previous:
            self._drafts[previous] = self.composer.toPlainText()
        # Each session starts from the operator's saved defaults, so a pack or
        # objective from the previously selected conversation cannot carry over.
        view = WorkbenchViewModel(config=self.settings)
        view.on_session_loaded(session, turns)
        self.session_config = view.config
        self.composer.setPlainText(self._drafts.get(target, ""))
        self.objective.setText(session.objective)
        with QSignalBlocker(self.filter):
            self.filter.clear()
        self._render(force=True)
        self._sync_controls()
        self.statusBar().showMessage(view.status)

    def _sync_controls(self) -> None:
        active = self.service.session_id is not None
        busy = self.turns.busy
        self.provider_settings.setEnabled(not busy)
        self.new_button.setEnabled(not busy)
        self.sessions.setEnabled(not busy)
        self.filter.setEnabled(active)
        self.export_button.setEnabled(active)
        self.provider.setEnabled(active and not busy)
        self.composer.setEnabled(active and not busy)
        self.send_button.setEnabled(active and not busy and self.provider.count() > 0)
        bridge = self.session_config.turn_policy != "single"
        self.step_button.setEnabled(active and not busy and bridge)
        hint = ""
        if active and bridge:
            try:
                next_provider = self.turns.next_bridge_provider(self.session_config)
                hint = f"Starter: {self.session_config.starter_provider} · Next: {next_provider.value}"
            except ValueError as exc:
                hint = str(exc)
        self.step_hint.setText(hint)
        self.stop_button.setEnabled(busy)

    def _apply_filter(self) -> None:
        self._render(force=True)

    def _render(self, *, force: bool = False) -> None:
        turns = self.transcript.get_renderable_turns()
        pending = turns.pop() if self.transcript.is_streaming else None
        needle = self.filter.text().strip().casefold()
        if force or turns != self._shown_turns:
            displayed = turns
            if needle:
                displayed = [turn for turn in turns if needle in format_transcript_turn(turn).casefold()]
            bar = self.history.verticalScrollBar()
            old_position = bar.value()
            at_end = old_position == bar.maximum()
            self.history.setPlainText(format_transcript(displayed))
            bar.setValue(bar.maximum() if at_end else old_position)
            self._shown_turns = turns
        live = format_transcript([pending]) if pending and pending.text else ""
        if needle and needle not in live.casefold():
            live = ""
        self.preview.setVisible(bool(live))
        if live:
            self.preview.setPlainText(live)
            self.preview.verticalScrollBar().setValue(self.preview.verticalScrollBar().maximum())
        else:
            self.preview.clear()

    def _bridge_step(self) -> None:
        if not self.service.session_id or self.turns.busy:
            return
        try:
            self.turns.bridge_step(self.session_config, self.composer.toPlainText())
        except (ValueError, RuntimeError, WorkbenchError, sqlite3.Error) as exc:
            self.statusBar().showMessage(str(exc))
            return
        self.composer.clear()

    def _send(self) -> None:
        provider = self.provider.currentData()
        if not provider or not self.service.session_id or self.turns.busy:
            return
        try:
            self.turns.send(ProviderName(provider), self.session_config, self.composer.toPlainText())
        except (ValueError, RuntimeError, WorkbenchError, sqlite3.Error) as exc:
            self.statusBar().showMessage(str(exc))
            return
        self.composer.clear()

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
        if not self._closed:
            self._closed = True
            self.turns.close()
            self.service.close()
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("ATTICUS")
    try:
        path = ensure_atticus_dir() / "transcripts.db"
        with SqliteStore(path) as store:
            window = QtWorkbench(store, SettingsController().load())
            window.show()
            try:
                return app.exec()
            finally:
                window.close()
    except (OSError, sqlite3.Error, WorkbenchError) as exc:
        QMessageBox.critical(None, "ATTICUS startup", str(exc))
        return 1
