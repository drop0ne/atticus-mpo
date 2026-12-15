"""Native menu commands shared by the keyboard and workbench controls."""
from __future__ import annotations

from collections.abc import Callable, Mapping

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMainWindow

_MENUS = {
    "&File": (
        ("session.new", "New session…", "Ctrl+N"),
        ("session.export", "Export Markdown…", "Ctrl+Shift+E"),
        ("app.quit", "Quit", "Ctrl+Q"),
    ),
    "&View": (("transcript.find", "Find in transcript", "Ctrl+F"),),
    "&Run": (
        ("turn.send", "Send", "Ctrl+Return"),
        ("turn.step", "Bridge Step", "Ctrl+Shift+Return"),
        ("turn.auto", "Bridge Auto", "Ctrl+Shift+B"),
        ("turn.stop", "Stop", "Escape"),
        ("worker.launch", "Launch worker…", "Ctrl+Alt+W"),
    ),
    "&Tools": (("settings.edit", "Settings…", "Ctrl+,"),),
    "&Help": (("help.about", "About ATTICUS", "F1"),),
}


class WorkbenchActions:
    def __init__(self, window: QMainWindow, handlers: Mapping[str, Callable[[], object]]) -> None:
        self._actions: dict[str, QAction] = {}
        for title, commands in _MENUS.items():
            menu = window.menuBar().addMenu(title)
            for identifier, label, shortcut in commands:
                action = QAction(label, window)
                action.setObjectName(identifier)
                action.setShortcut(QKeySequence(shortcut))
                action.triggered.connect(handlers[identifier])
                menu.addAction(action)
                self._actions[identifier] = action

    def __getitem__(self, identifier: str) -> QAction:
        return self._actions[identifier]

    def refresh(self, *, active: bool, main_busy: bool, worker_busy: bool, provider: bool, bridge: bool, auto: bool) -> None:
        busy = main_busy or worker_busy
        self["worker.launch"].setEnabled(active and provider and not busy)
        self["session.new"].setEnabled(not busy)
        self["session.export"].setEnabled(active)
        self["settings.edit"].setEnabled(not busy)
        self["transcript.find"].setEnabled(active)
        self["turn.send"].setEnabled(active and not busy and provider)
        self["turn.step"].setEnabled(active and not busy and bridge)
        self["turn.auto"].setEnabled(active and not busy and auto)
        self["turn.stop"].setEnabled(main_busy)
