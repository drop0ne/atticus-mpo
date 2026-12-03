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
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.types import ProgramSettings, ProviderName
from services.worker_plan import WorkerPlan
from services.worker_run import WorkerSnapshot


def _plain_label() -> QLabel:
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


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
    export_requested = Signal(object)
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
        layout = QVBoxLayout(self)
        identity = _plain_label()
        identity.setText(f"Parent: {plan.parent_name} ({plan.parent_id})\n"
                         f"Objective: {plan.objective}\nProvider: {plan.provider.value} · Model: {plan.model_id}")
        layout.addWidget(identity)
        self.status = _plain_label()
        layout.addWidget(self.status)
        self.progress = _plain_label()
        layout.addWidget(self.progress)
        layout.addWidget(QLabel("Staged worker responses"))
        self.responses = QListWidget()
        self.responses.setAccessibleName("Staged worker responses")
        self.responses.setMaximumHeight(86)
        layout.addWidget(self.responses)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setAccessibleName("Selected response")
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
        self.export.setToolTip("Copy the selected finalized response, or the latest complete response, to the original parent.")
        self.discard = QPushButton("Cancel && Discard")
        for btn in (self.pause, self.resume, self.finish, self.export, self.discard):
            row.addWidget(btn)
        layout.addLayout(row)
        self.notice = _plain_label()
        layout.addWidget(self.notice)
        self.pause.clicked.connect(self.pause_requested.emit)
        self.resume.clicked.connect(lambda: self.resume_requested.emit(self.instruction.toPlainText()))
        self.finish.clicked.connect(self.finish_requested.emit)
        self.export.clicked.connect(lambda: self.export_requested.emit(self._selected_number()))
        self.discard.clicked.connect(self.discard_requested.emit)

    def show_snapshot(self, snapshot: WorkerSnapshot) -> None:
        previous = self._snapshot
        self._snapshot = snapshot
        self.status.setText(f"{snapshot.state} · {snapshot.message}")
        self.progress.setText(f"{len(snapshot.responses)}/{self._limit} turns · {snapshot.elapsed_seconds}s elapsed")
        if previous is None or previous.responses != snapshot.responses:
            for response in snapshot.responses[self.responses.count():]:
                inputs = response.input_tokens if response.input_tokens is not None else "unknown"
                outputs = response.output_tokens if response.output_tokens is not None else "unknown"
                receipt = "usage recorded" if response.usage_saved else "usage unconfirmed"
                status = "complete" if response.complete else "partial"
                self.responses.addItem(f"Turn {response.number} · {status} · {inputs} in / {outputs} out · {receipt}")
            self._selection()
        if self.preview.toPlainText() != snapshot.preview:
            self.preview.setPlainText(snapshot.preview)
        self._buttons()

    def _selected_number(self) -> int | None:
        index = self.responses.currentRow()
        if index < 0 or self._snapshot is None:
            return None
        return self._snapshot.responses[index].number

    def _selection(self) -> None:
        s = self._snapshot
        if s and s.responses:
            self.detail.setPlainText(s.responses[self.responses.currentRow()].text)
        self._buttons()

    def _buttons(self) -> None:
        s = self._snapshot
        if s is None:
            return
        self.pause.setEnabled(s.can_pause)
        self.instruction.setEnabled(s.can_resume)
        self.resume.setEnabled(s.can_resume and bool(self.instruction.toPlainText().strip()))
        self.finish.setEnabled(s.can_finish)
        row = self.responses.currentRow()
        self.export.setEnabled(s.can_export and (row < 0 or s.responses[row].complete))
        self.discard.setEnabled(s.can_discard)

    def release(self) -> None:
        """Allow the owner to close after reconciliation or failed startup."""
        self._may_close = True
        self.close()

    def confirm_discard(self) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Close active worker?")
        box.setText("Return to the worker or cancel it and discard its staged output. "
                    "Responses already sent to the parent will remain there.")
        back = box.addButton("Return to worker", QMessageBox.ButtonRole.RejectRole)
        discard = box.addButton("Cancel && Discard", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(back)
        box.exec()
        return box.clickedButton() is discard

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._may_close or (self._snapshot and self._snapshot.terminal):
            event.accept()
            self.closed.emit()
            return
        event.ignore()
        if not self._close_pending and self.confirm_discard():
            # The native confirmation dialog runs a nested Qt event loop. A
            # provider can finish (and its usage can be saved) while it is open.
            if self._snapshot is not None and self._snapshot.terminal:
                event.accept()
                self.closed.emit()
            else:
                self._close_pending = True
                self.discard_requested.emit()

    @property
    def close_pending(self) -> bool:
        return self._close_pending
