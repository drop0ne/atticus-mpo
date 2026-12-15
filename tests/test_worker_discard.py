"""Exercise both discard routes and retry against the actual Qt owner and SQLite."""
from __future__ import annotations

import os
import time
from threading import Event

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QCoreApplication, QEvent, QTimer
from PySide6.QtWidgets import QApplication, QDialog

from core.session_executor import SessionTurnResult
from core.types import ProgramSettings, ProviderName
from persistence.sqlite_store import SqliteStore
from services.session_turn_adapter import ProviderTurnAdapter
from ui.qt_workbench import QtWorkbench
from ui.qt_worker_window import WorkerLaunchDialog, WorkerWindow


def wait_for(predicate, *, pump=True):
    end = time.monotonic() + 5
    while not predicate() and time.monotonic() < end:
        if pump:
            QApplication.processEvents()
        time.sleep(0.003)
    assert predicate()


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    cfg = ProgramSettings(enabled_providers=("ollama",), starter_provider=ProviderName.OLLAMA,
                          ollama_model="fixture:latest", max_bridge_turns=3)
    calls = []
    release = Event()
    cancelled = Event()

    def configure(dialog):
        assert not dialog.error.text()
        dialog.objective.setPlainText("private objective")
        return QDialog.DialogCode.Accepted

    def execute(adapter, *, history, on_chunk, stop_event, **_):
        calls.append(len(history))
        if history:
            on_chunk("private preview")
            if stop_event.wait(4):
                cancelled.set()
            assert release.wait(4)
        return SessionTurnResult(not history, text="private partial" if history else "picked hidden",
                                 cancelled=bool(history), complete=not history, input_tokens=5,
                                 output_tokens=2, provider="ollama", model_id=adapter.dispatch_model_id)

    monkeypatch.setattr(WorkerLaunchDialog, "exec", configure)
    monkeypatch.setattr(ProviderTurnAdapter, "execute_typed", execute)
    with SqliteStore(tmp_path / "worker.db") as db:
        sid = db.new_session("Parent", "Test")
        main = QtWorkbench(db, cfg)
        main.show()
        try:
            yield main, db, sid, calls, cancelled, release
        finally:
            release.set()
            main.close()
            wait_for(lambda: main._closed)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def launch(main):
    main.commands["worker.launch"].trigger()
    view = main.workers.active_window
    assert view is not None
    wait_for(view.finish.isEnabled)
    return view


def resume(view):
    view.instruction.setPlainText("private followup")
    view.resume.click()
    wait_for(lambda: view.preview.toPlainText() == "private preview")


@pytest.mark.parametrize("route", ["button", "close"])
@pytest.mark.parametrize("streaming", [False, True])
def test_retire_discarded_view_only_after_usage_reconciliation(desktop, route, streaming, monkeypatch):
    main, db, sid, calls, cancelled, release = desktop
    owner = main.workers
    view = launch(main)
    run = owner._registry.active
    view.detail.setTextCursor(view.detail.document().find("picked"))
    view.export.click()
    view.export.click()
    if streaming:
        resume(view)
    if route == "button":
        view.discard.click()
    else:
        monkeypatch.setattr(WorkerWindow, "confirm_discard", lambda self: True)
        assert not view.close()
    if streaming:
        wait_for(cancelled.is_set)
        assert owner.busy and owner._registry.active is run
        assert not view.resume.isEnabled() and not view.export.isEnabled()
        assert not main.commands["worker.launch"].isEnabled()
        release.set()
    wait_for(lambda: not owner.busy)
    turns = db.load_turns(sid)
    assert len(turns) == 1 and turns[0].visibility == "user"
    assert turns[0].text.endswith("picked") and "hidden" not in turns[0].text
    assert calls == ([0, 2] if streaming else [0])
    assert len(db.audit.query(action="worker.record_usage", session_id=sid)) == len(calls)
    parent = db.get_session(sid)
    assert (parent.total_input_tokens, parent.total_output_tokens) == (5 * len(calls), 2 * len(calls))
    assert owner._registry.active is None and not owner._timer.isActive()
    assert not owner._windows and not owner._registry._runs
    assert view._snapshot is None
    assert main.commands["worker.launch"].isEnabled()


def test_successful_view_survives_another_discard(desktop):
    main, db, sid, calls, _, _release = desktop
    kept = launch(main)
    kept.finish.click()
    wait_for(lambda: not main.workers.busy)
    discarded = launch(main)
    discarded.discard.click()
    wait_for(lambda: not main.workers.busy)
    assert len(main.workers._windows) == len(main.workers._registry._runs) == 1
    assert kept.isVisible() and kept.export.isEnabled()
    kept.export.click()
    assert [t.visibility for t in db.load_turns(sid)] == ["internal", "user"]
    assert calls == [0, 0]


def test_retry_failed_internal_save_after_fault_clears(desktop):
    main, db, sid, calls, _, _release = desktop
    view = launch(main)
    db._db.execute("CREATE TEMP TRIGGER fail BEFORE INSERT ON turns BEGIN SELECT RAISE(FAIL,'test'); END")
    view.finish.click()
    wait_for(lambda: not main.workers.busy)
    assert not db.load_turns(sid) and not view.export.isEnabled()
    assert view.detail.toPlainText() == "picked hidden"
    assert view.retry.isEnabled()
    view.retry.click()
    assert view.retry.isEnabled() and not db.load_turns(sid)
    db._db.execute("DROP TRIGGER fail")
    view.retry.click()
    assert not view.retry.isEnabled() and view.export.isEnabled()
    view.retry.click()
    assert [t.visibility for t in db.load_turns(sid)] == ["internal"]
    assert len(db.audit.query(action="worker.record_usage", session_id=sid)) == 1
    assert len(db.audit.query(action="worker.merge", session_id=sid)) == 1
    assert calls == [0]


def test_delayed_owner_drains_failed_turn_without_automatic_handoff(desktop, monkeypatch):
    main, db, sid, calls, _, _release = desktop
    monkeypatch.setattr("core.session._SAVE_ACK_TIMEOUT", 0.04)
    main.commands["worker.launch"].trigger()
    view = main.workers.active_window
    run = main.workers._registry.active
    # Simulate a native modal operation that does not process Qt timer ticks.
    wait_for(lambda: run.worker.get_result() is not None, pump=False)
    assert main.workers.busy and not run.worker.get_result().success
    wait_for(lambda: not main.workers.busy)
    assert not db.load_turns(sid) and not view.export.isEnabled()
    assert not view.retry.isEnabled()
    assert len(db.audit.query(action="worker.record_usage", session_id=sid)) == 1
    assert calls == [0]


def test_shutdown_during_discard_waits_for_billed_terminal(desktop):
    main, db, sid, calls, cancelled, release = desktop
    view = launch(main)
    resume(view)
    view.discard.click()
    assert not main.close() and not main.close()
    wait_for(cancelled.is_set)
    assert not main._closed and main.workers.busy
    release.set()
    wait_for(lambda: main._closed)
    assert not main.workers._windows and not main.workers._registry._runs
    assert not main.workers._timer.isActive()
    assert not db.load_turns(sid) and calls == [0, 2]
    assert len(db.audit.query(action="worker.record_usage", session_id=sid)) == 2


def test_shutdown_unwinds_active_confirmation_dialog(desktop):
    main, db, sid, calls, _, _release = desktop
    view = launch(main)
    # The owner's timer must still reconcile the paused run inside QMessageBox.exec.
    watchdog = QTimer()
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(lambda: QApplication.activeModalWidget().close())
    watchdog.start(5000)
    QTimer.singleShot(0, main.close)
    view.close()
    assert watchdog.isActive()
    watchdog.stop()
    wait_for(lambda: main._closed)
    assert not main.workers._windows and not main.workers._registry._runs
    assert not db.load_turns(sid) and calls == [0]
    assert len(db.audit.query(action="worker.record_usage", session_id=sid)) == 1


def test_replayed_export_refreshes_retained_window(desktop, monkeypatch):
    from core.errors import PersistenceError
    main, db, sid, calls, *_ = desktop
    view = launch(main)
    view.finish.click()
    wait_for(lambda: not main.workers.busy)
    original = db.append_worker_handoff

    def lost(*args, **kwargs):
        assert original(*args, **kwargs)
        raise PersistenceError("lost confirmation")

    with monkeypatch.context() as patch:
        patch.setattr(db, "append_worker_handoff", lost)
        view.export.click()
    changes = []
    main.workers.changed.connect(lambda: changes.append(True))
    view.export.click()
    assert changes and len(main.service.get_transcript()) == len(db.load_turns(sid)) == 2
    assert calls == [0]
