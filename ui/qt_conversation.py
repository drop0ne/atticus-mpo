"""Session browser, composer and transcript projection for the native workbench."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.types import Turn
from services.formatting import format_transcript, format_transcript_turn
from ui.qt_actions import WorkbenchActions


def _button(action: QAction) -> QToolButton:
    button = QToolButton()
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
    button.setDefaultAction(action)
    button.setAccessibleName(action.text())
    return button


class ConversationPane(QSplitter):
    def __init__(self, commands: WorkbenchActions) -> None:
        super().__init__()
        self._shown_turns: list[Turn] = []
        sidebar = QWidget()
        side = QVBoxLayout(sidebar)
        side.addWidget(QLabel("Sessions"))
        self.sessions = QListWidget()
        self.sessions.setAccessibleName("Saved sessions")
        side.addWidget(self.sessions)
        self.new_button = _button(commands["session.new"])
        side.addWidget(self.new_button)
        self.addWidget(sidebar)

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
        toolbar.addWidget(self.provider)
        self.filter = QLineEdit()
        self.filter.setAccessibleName("Filter transcript")
        self.filter.setPlaceholderText("Filter transcript")
        self.filter.setClearButtonEnabled(True)
        toolbar.addWidget(self.filter)
        self.export_button = _button(commands["session.export"])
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
        self.stop_button = _button(commands["turn.stop"])
        self.step_button = _button(commands["turn.step"])
        self.step_hint = QLabel()
        self.step_hint.setWordWrap(True)
        panel.addWidget(self.step_hint)
        self.auto_hint = QLabel()
        self.auto_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.auto_hint.setWordWrap(True)
        panel.addWidget(self.auto_hint)
        self.auto_button = _button(commands["turn.auto"])
        actions.addWidget(self.step_button)
        actions.addWidget(self.auto_button)
        self.send_button = _button(commands["turn.send"])
        actions.addWidget(self.stop_button)
        actions.addWidget(self.send_button)
        panel.addLayout(actions)
        self.addWidget(detail)
        sidebar.setMinimumWidth(145)
        self.setCollapsible(0, False)
        self.setCollapsible(1, False)
        self.setStretchFactor(1, 1)
        self.setSizes([230, 810])


    def render_transcript(self, turns: list[Turn], *, streaming: bool, force: bool = False) -> None:
        pending = turns.pop() if streaming else None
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
