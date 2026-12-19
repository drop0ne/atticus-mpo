"""Qt ownership of detached worker views and the single lifecycle poll timer."""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QDialog, QWidget

from core.errors import WorkbenchError
from core.trace_context import bind_trace
from core.types import ProgramSettings
from services.operator_worker_registry import OperatorWorkerRegistry
from services.session_workspace import SessionWorkspace
from services.worker_plan import WorkerPlan, plan_worker
from services.worker_run import WorkerRun
from ui.qt_worker_window import WorkerLaunchDialog, WorkerWindow


@dataclass(frozen=True)
class DetachedWorker:
    run: WorkerRun
    window: WorkerWindow


class WorkerWindows(QObject):
    busy_changed = Signal(bool)
    changed = Signal()
    status = Signal(str)

    def __init__(self, workspace: SessionWorkspace, parent: QWidget) -> None:
        super().__init__(parent)
        self._workspace = workspace
        self._parent = parent
        self._windows: dict[str, DetachedWorker] = {}
        self._registry = OperatorWorkerRegistry()
        self._dialog: WorkerLaunchDialog | None = None
        self._shutting_down = False
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._poll)

    @property
    def busy(self) -> bool:
        return self._dialog is not None or self._registry.active is not None

    @property
    def active_window(self) -> WorkerWindow | None:
        run = self._registry.active
        return self._windows[run.worker.session_id].window if run is not None else None

    def launch(self, config: ProgramSettings) -> None:
        if self.busy or self._shutting_down:
            return
        sid = self._workspace.conversation.session_id
        if not sid:
            self.status.emit("Select a parent session before launching a worker.")
            return
        dialog = WorkerLaunchDialog(config, self._parent)
        self._dialog = dialog
        self.busy_changed.emit(True)
        try:
            while not self._shutting_down and dialog.exec() == QDialog.DialogCode.Accepted:
                if self._shutting_down or self._workspace.conversation.session_id != sid:
                    self.status.emit("The worker's original parent is no longer selected.")
                    return
                try:
                    plan = plan_worker(
                        config, self._workspace.store.get_session(sid),
                        self._workspace.transcript.get_committed_typed_turns() if dialog.context.isChecked() else (),
                        dialog.objective.toPlainText(), provider=dialog.provider.currentData(),
                        model_id=dialog.model.text().strip() or None, include_parent_history=dialog.context.isChecked(),
                        turn_limit=dialog.limit.value(), has_unpriced_turns=(
                            config.max_spend_usd is not None and self._workspace.store.has_unpriced_auto_turns(sid)
                        ),
                    )
                except (ValueError, WorkbenchError) as exc:
                    dialog.error.setText(str(exc))
                    dialog.error.show()
                    continue
                with bind_trace(session_id=sid, actor="operator"):
                    self._open(plan)
                return
        except (ValueError, RuntimeError, OSError, WorkbenchError, sqlite3.Error) as exc:
            self.status.emit(f"Could not launch worker: {exc}")
        finally:
            self._dialog = None
            dialog.deleteLater()
            if self._registry.active is None:
                self.busy_changed.emit(False)

    def _open(self, plan: WorkerPlan) -> None:
        worker = plan.build_worker()
        run = WorkerRun(plan, worker, self._workspace.conversation, self._workspace.store)
        window = None
        started = False
        try:
            window = WorkerWindow(plan, worker.session_id, self._parent)
            entry = DetachedWorker(run, window)
            window.pause_requested.connect(lambda: self._action(entry, run.pause))
            window.resume_requested.connect(lambda text: self._resume(entry, text))
            window.finish_requested.connect(lambda: self._action(entry, run.finish))
            window.retry_requested.connect(lambda: self._retry(entry))
            window.export_requested.connect(lambda number, selection: self._export(entry, number, selection))
            window.discard_requested.connect(lambda: self._action(entry, run.discard))
            window.closed.connect(lambda: self._closed(entry))
            with self._registry.launch(run):
                self._windows[worker.session_id] = entry
                window.show_snapshot(run.snapshot())
                window.show()
            started = True
        finally:
            if not started:
                run.abandon_launch()
                if window is not None:
                    window.release()
        self._timer.start()
        self.status.emit(f"Worker started for parent {plan.parent_name} ({plan.parent_id}).")

    def _closed(self, entry: DetachedWorker) -> None:
        run_id = entry.run.worker.session_id
        if self._windows.get(run_id) is entry:
            self._registry.forget(entry.run)
            del self._windows[run_id]

    def _action(self, entry: DetachedWorker, callback: Callable[[], None]) -> bool:
        if self._shutting_down or self._windows.get(entry.run.worker.session_id) is not entry:
            return False
        try:
            callback()
        except (ValueError, RuntimeError, WorkbenchError, sqlite3.Error) as exc:
            entry.window.notice.setText(str(exc))
            return False
        entry.window.notice.clear()
        entry.window.show_snapshot(entry.run.snapshot())
        return True

    def _resume(self, entry: DetachedWorker, text: str) -> None:
        if self._action(entry, lambda: entry.run.resume(text)):
            entry.window.instruction.clear()

    def _retry(self, entry: DetachedWorker) -> None:
        if self._action(entry, entry.run.retry_handoff):
            self.status.emit(entry.run.snapshot().message)
            if entry.run.plan.parent_id == self._workspace.conversation.session_id:
                self.changed.emit()

    def _export(self, entry: DetachedWorker, number: int, selection: tuple[int, int] | None) -> None:
        if self._shutting_down or self._windows.get(entry.run.worker.session_id) is not entry:
            return
        try:
            inserted = entry.run.export(number, selection=selection)
        except (ValueError, WorkbenchError, sqlite3.Error) as exc:
            entry.window.notice.setText(str(exc))
            return
        entry.window.notice.setText("Selection saved to the original parent." if inserted
                                    else "This selection was already saved to the original parent.")
        if entry.run.plan.parent_id == self._workspace.conversation.session_id:
            self.changed.emit()

    def _poll(self) -> None:
        update = self._registry.poll()
        if update is None:
            return
        run, snapshot = update
        entry = self._windows[run.worker.session_id]
        entry.window.show_snapshot(snapshot)
        if snapshot.terminal:
            self._timer.stop()
            self.status.emit(snapshot.message)
            if entry.run.plan.parent_id == self._workspace.conversation.session_id:
                self.changed.emit()
            if self._shutting_down or entry.window.close_pending:
                entry.window.release()
            self.busy_changed.emit(False)

    def request_shutdown(self) -> None:
        self._shutting_down = True
        if self._dialog is not None:
            self._dialog.reject()
        for entry in tuple(self._windows.values()):
            if entry.run is self._registry.active:
                entry.run.discard()
                entry.window.show_snapshot(entry.run.snapshot())
            else:
                entry.window.release()
