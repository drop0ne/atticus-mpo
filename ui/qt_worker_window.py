"""Native input and presentation for an operator-launched detached worker."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.types import ProgramSettings, ProviderName
from services.worker_plan import WorkerPlan
from services.worker_run import StagedResponse, WorkerSnapshot


def _plain_label() -> QLabel:
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _source_range(text: str, start: int, end: int) -> tuple[int, int] | None:
    """Translate Qt UTF-16 positions into offsets in the original response."""
    source = 0
    units = 0
    first = None
    while source < len(text) and units < end:
        if units == start:
            first = source
        units += 2 if ord(text[source]) > 0xFFFF else 1
        # QTextDocument stores a CRLF pair as a single paragraph separator.
        source += 2 if text.startswith("\r\n", source) else 1
    return (first, source) if first is not None and units == end else None


class WorkerLaunchDialog(QDialog):
    def __init__(self, config: ProgramSettings, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Launch worker")
        self.resize(470, 320)
        form = QFormLayout(self)
        self.objective = QPlainTextEdit()
        self.objective.setMaximumHeight(92)
        form.addRow("&Worker objective", self.objective)
        self.provider = QComboBox()
        for provider in ProviderName:
            if provider in config.enabled_providers:
                self.provider.addItem(provider.value, provider.value)
        self.provider.setCurrentIndex(self.provider.findData(config.starter_provider.value))
        form.addRow("&Provider", self.provider)
        self.model = QLineEdit()
        form.addRow("&Model override", self.model)

        def update_model() -> None:
            value = self.provider.currentData()
            self.model.clear()
            default = config.model_for(ProviderName(value)) if value else ""
            self.model.setPlaceholderText(default or "Enter a model")
        self.provider.currentIndexChanged.connect(update_model)
        update_model()
        self.limit = QSpinBox()
        self.limit.setRange(1, 50)
        self.limit.setValue(config.max_bridge_turns)
        form.addRow("&Turn limit", self.limit)
        self.context = QCheckBox("Include recent parent conversation history")
        form.addRow(self.context)
        self.error = _plain_label()
        self.error.hide()
        form.addRow(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        launch = buttons.button(QDialogButtonBox.StandardButton.Ok)
        launch.setText("Launch worker")

        def validate() -> None:
            launch.setEnabled(bool(self.objective.toPlainText().strip()) and self.provider.currentIndex() >= 0)
        self.objective.textChanged.connect(validate)
        self.provider.currentIndexChanged.connect(validate)
        validate()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class WorkerWindow(QWidget):
    """Display the staged responses and signal operator intent to the run owner."""
    pause_requested = Signal()
    resume_requested = Signal(str)
    finish_requested = Signal()
    retry_requested = Signal()
    export_requested = Signal(int, object)
    discard_requested = Signal()
    closed = Signal()

    def __init__(self, plan: WorkerPlan, run_id: str, parent: QWidget) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(f"Worker · {plan.provider.value} · {run_id}")
        self.resize(690, 660)
        self._limit = plan.turn_limit
        self._snapshot: WorkerSnapshot | None = None
        self._close_pending = False
        self._may_close = False
        self._confirmation: QMessageBox | None = None
        layout = QVBoxLayout(self)
        self._identity = _plain_label()
        self._identity.setText(f"Parent: {plan.parent_name} ({plan.parent_id})\n"
                               f"Objective: {plan.objective}\nProvider: {plan.provider.value} · Model: {plan.model_id}")
        layout.addWidget(self._identity)
        self.status = _plain_label()
        layout.addWidget(self.status)
        self.progress = _plain_label()
        layout.addWidget(self.progress)
        layout.addWidget(QLabel("Staged worker transcript"))
        self.responses = QListWidget()
        self.responses.setAccessibleName("Staged worker transcript")
        self.responses.setMaximumHeight(86)
        layout.addWidget(self.responses)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setAccessibleName("Selected transcript entry")
        self.responses.currentRowChanged.connect(self._selection)
        layout.addWidget(self.detail, 2)
        layout.addWidget(QLabel("Streaming preview"))
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("Streaming preview")
        layout.addWidget(self.preview, 1)
        layout.addWidget(QLabel("Next instruction"))
        self.instruction = QPlainTextEdit()
        self.instruction.setAccessibleName("Next worker instruction")
        self.instruction.setMaximumHeight(80)
        self.instruction.textChanged.connect(self._buttons)
        layout.addWidget(self.instruction)
        row = QHBoxLayout()
        self.pause = QPushButton("Pause")
        self.pause.setToolTip("Pause at the next safe response boundary.")
        self.resume = QPushButton("Send / Resume")
        self.finish = QPushButton("Finish")
        self.export = QPushButton("Send to Main Chat")
        self.export.setToolTip("Send the highlighted passage from a finalized response. Without a highlight, "
                               "send the selected response or the latest complete response to the original parent.")
        self.discard = QPushButton("Cancel && Discard")
        self.discard.setToolTip("Close after usage is recorded. Earlier explicit imports remain in the parent.")
        for btn in (self.pause, self.resume, self.finish, self.export, self.discard):
            row.addWidget(btn)
        layout.addLayout(row)
        self.retry = QPushButton("Retry saving the completed result")
        self.retry.setToolTip("Check the original parent receipt and retry the save without another provider call.")
        self.retry.hide()
        layout.addWidget(self.retry)
        self.notice = _plain_label()
        layout.addWidget(self.notice)
        self.pause.clicked.connect(self.pause_requested.emit)
        self.resume.clicked.connect(lambda: self.resume_requested.emit(self.instruction.toPlainText()))
        self.finish.clicked.connect(self.finish_requested.emit)
        self.retry.clicked.connect(self.retry_requested.emit)
        self.export.clicked.connect(self._request_export)
        self.discard.clicked.connect(self._request_discard)

    def show_snapshot(self, snapshot: WorkerSnapshot) -> None:
        previous = self._snapshot
        self._snapshot = snapshot
        self.status.setText(f"{snapshot.state} · {snapshot.message}")
        self.progress.setText(f"{len(snapshot.responses)}/{self._limit} turns · {snapshot.elapsed_seconds}s elapsed")
        if (previous is None or previous.responses != snapshot.responses
                or previous.instructions != snapshot.instructions):
            # Each accepted operator instruction follows the response that prompted it.
            for row in range(self.responses.count(), len(snapshot.responses) + len(snapshot.instructions)):
                index = row // 2
                if row % 2:
                    instruction = snapshot.instructions[index]
                    item = QListWidgetItem(f"Operator → turn {index + 2} · {instruction}")
                    self.responses.addItem(item)
                    continue
                response = snapshot.responses[index]
                inputs = response.input_tokens if response.input_tokens is not None else "unknown"
                outputs = response.output_tokens if response.output_tokens is not None else "unknown"
                receipt = "usage recorded" if response.usage_saved else "usage unconfirmed"
                status = "complete" if response.complete else "partial"
                item = QListWidgetItem(f"Turn {response.number} · {status} · {inputs} in / {outputs} out · {receipt}")
                item.setData(Qt.ItemDataRole.UserRole, response.number)
                self.responses.addItem(item)
            if self.responses.currentRow() < 0:
                self._selection()
        if self.preview.toPlainText() != snapshot.preview:
            self.preview.setPlainText(snapshot.preview)
        self._buttons()

    def _displayed_response(self) -> StagedResponse | None:
        snapshot = self._snapshot
        if snapshot is None or not snapshot.responses:
            return None
        item = self.responses.currentItem()
        if item is None:
            return snapshot.responses[-1]
        number = item.data(Qt.ItemDataRole.UserRole)
        return snapshot.responses[number - 1] if number is not None else None

    def _request_export(self) -> None:
        response = self._displayed_response()
        if response is None or not response.complete:
            return
        cursor = self.detail.textCursor()
        selection = None
        if cursor.hasSelection():
            # A selection must refer to the canonical text of this displayed response.
            raw = response.text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\u2029")
            if raw == self.detail.document().toRawText():
                selection = _source_range(response.text, cursor.selectionStart(), cursor.selectionEnd())
            if selection is None:
                self.notice.setText("Could not match the highlighted passage to the finalized response.")
                return
        self.export_requested.emit(response.number, selection)

    def _selection(self) -> None:
        response = self._displayed_response()
        if response is not None:
            self.detail.setPlainText(response.text)
        elif self._snapshot and self.responses.currentRow() >= 0:
            self.detail.setPlainText(self._snapshot.instructions[self.responses.currentRow() // 2])
        else:
            self.detail.clear()
        self._buttons()

    def _buttons(self) -> None:
        s = self._snapshot
        if s is None:
            return
        self.pause.setEnabled(s.can_pause)
        self.instruction.setEnabled(s.can_resume)
        self.resume.setEnabled(s.can_resume and bool(self.instruction.toPlainText().strip()))
        self.finish.setEnabled(s.can_finish)
        self.retry.setEnabled(s.can_retry)
        self.retry.setVisible(s.can_retry)
        response = self._displayed_response()
        self.export.setEnabled(bool(s.can_export and response and response.complete and response.usage_saved))
        self.discard.setEnabled(s.can_discard)

    def release(self) -> None:
        """Allow the owner to close after reconciliation or failed startup."""
        self._may_close = True
        if self._confirmation is not None:
            # Unwind the nested dialog so the pending closeEvent can retire the view.
            self._confirmation.reject()
        else:
            self.close()

    def _request_discard(self) -> None:
        if not self._close_pending and self._snapshot and not self._snapshot.terminal:
            self._close_pending = True
            self.discard_requested.emit()

    def confirm_discard(self) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Close active worker?")
        box.setText("Return to the worker or cancel it and discard its staged output. "
                    "Responses already sent to the parent will remain there.")
        back = box.addButton("Return to worker", QMessageBox.ButtonRole.RejectRole)
        discard = box.addButton("Cancel && Discard", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(back)
        self._confirmation = box
        try:
            box.exec()
            return box.clickedButton() is discard
        finally:
            self._confirmation = None
            box.deleteLater()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._may_close and self._snapshot and not self._snapshot.terminal:
            event.ignore()
            if self._close_pending or self._confirmation is not None:
                return
            confirmed = self.confirm_discard()
            # Completion or owner shutdown may have occurred in the nested loop.
            if not self._may_close:
                if not confirmed:
                    return
                if not self._snapshot.terminal:
                    self._request_discard()
                    return
        # Do not keep staged text accessible until a deferred Qt deletion runs.
        self.setEnabled(False)
        self._snapshot = None
        self.responses.clear()
        for field in (self.detail, self.preview, self.instruction):
            field.clear()
        for label in (self._identity, self.status, self.notice):
            label.clear()
        event.accept()
        self.closed.emit()

    @property
    def close_pending(self) -> bool:
        return self._close_pending
