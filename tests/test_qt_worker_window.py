"""Detached Qt windows drive one real headless worker and a disposable parent."""
from __future__ import annotations

import os
import time
from threading import Event

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from core.session_executor import SessionTurnResult
from core.types import ProgramSettings, SecretStr
from persistence.sqlite_store import SqliteStore
from services.session_turn_adapter import ProviderTurnAdapter
from services.session_workspace import SessionWorkspace
from services.settings_controller import SettingsController
from ui.qt_worker_window import WorkerLaunchDialog, WorkerWindow
from ui.qt_worker_windows import WorkerWindows


def until(app, predicate):
    end = time.monotonic() + 5
    while not predicate() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.004)
    assert predicate()


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    cfg = ProgramSettings(enabled_providers=("openai",), openai_key=SecretStr("fixture"), max_bridge_turns=3)
    with SqliteStore(tmp_path / "workers.db") as store:
        parent = store.new_session("Duplicate", "Main objective")
        settings = SettingsController()
        settings.update(cfg)
        workspace = SessionWorkspace(store, settings)
        workspace.select(parent, "")
        owner = QWidget()
        windows = WorkerWindows(workspace, owner)

        def accept(dialog):
            assert windows.busy
            assert not dialog.context.isChecked()
            dialog.objective.setPlainText("Detached objective")
            return QDialog.DialogCode.Accepted
        monkeypatch.setattr(WorkerLaunchDialog, "exec", accept)
        yield app, windows, cfg, store, parent, workspace
        windows.request_shutdown()
        until(app, lambda: not windows.busy)
        owner.close()


def test_real_detached_controls_and_explicit_parent_export(desktop, monkeypatch):
    app, windows, cfg, store, sid, workspace = desktop
    histories = []

    def execute(adapter, *, history, objective, on_chunk, **_):
        assert objective == "Detached objective"
        histories.append([t.text for t in history])
        on_chunk("transient preview")
        return SessionTurnResult(True, text=f"response {len(histories)}", output_tokens=2,
                                 input_tokens=7, provider="openai", model_id=adapter.dispatch_model_id)
    monkeypatch.setattr(ProviderTurnAdapter, "execute_typed", execute)
    windows.launch(cfg)
    window = windows.active_window
    assert window and window.isWindow()
    until(app, window.finish.isEnabled)
    assert window.detail.toPlainText() == "response 1"
    assert not window.preview.toPlainText()
    assert window.export.isEnabled()
    assert not store.load_turns(sid)
    window.instruction.setPlainText("Continue once")
    window.resume.click()
    assert not window.instruction.toPlainText()
    until(app, lambda: window.finish.isEnabled() and window.responses.count() == 3)
    assert histories == [[], ["response 1", "Continue once"]]
    assert window.responses.item(0).text().startswith("Turn 1")
    assert "Continue once" in window.responses.item(1).text()
    assert window.responses.item(2).text().startswith("Turn 2")
    window.responses.setCurrentRow(1)
    assert window.detail.toPlainText() == "Continue once" and not window.export.isEnabled()
    window.finish.click()
    until(app, lambda: not windows.busy)
    assert not windows._timer.isActive()
    assert window.isVisible()
    assert "response 1" in store.load_turns(sid)[0].text
    assert store.load_turns(sid)[0].visibility == "internal"
    other = store.new_session("Duplicate", "Other")
    workspace.select(other, "")
    window.responses.setCurrentRow(0)
    window.export.click()
    window.export.click()
    turns = store.load_turns(sid)
    assert len(turns) == 2
    assert "response 1" in turns[1].text and "response 2" not in turns[1].text
    assert turns[1].visibility == "user"
    assert not store.load_turns(other)
    assert not workspace.conversation.get_transcript()
    assert window.close()
    assert not windows._windows


def test_highlighted_finalized_passages_and_latest_whole_response(desktop, monkeypatch):
    app, windows, cfg, store, sid, workspace = desktop
    source = "before🔵\r\nfirst\xa0line\r\nsecond🚀\rend\u2028tail"

    def execute(adapter, *, on_chunk, **_):
        on_chunk("preview only")
        return SessionTurnResult(True, text=source, input_tokens=1, output_tokens=2,
                                 provider="openai", model_id=adapter.dispatch_model_id)
    monkeypatch.setattr(ProviderTurnAdapter, "execute_typed", execute)
    windows.launch(cfg)
    window = windows.active_window
    until(app, window.finish.isEnabled)
    window.finish.click()
    until(app, lambda: not windows.busy)
    other = store.new_session("Duplicate", "Other")
    workspace.select(other, "")

    # No row selection: detail shows the latest response. Qt counts UTF-16 units
    # and normalizes CRLF, CR, NBSP and line separators in its plain-text view.
    window.responses.setCurrentRow(-1)
    view = window.detail.toPlainText()
    assert view == "before🔵\nfirst line\nsecond🚀\nend\ntail"
    cursor = window.detail.textCursor()

    def highlight(passage):
        start = view.index(passage)
        left = len(view[:start].encode("utf-16-le")) // 2
        right = left + len(passage.encode("utf-16-le")) // 2
        cursor.setPosition(right)
        cursor.setPosition(left, QTextCursor.MoveMode.KeepAnchor)
        window.detail.setTextCursor(cursor)

    highlight("first line\nsecond🚀")
    window.export.click()
    window.export.click()
    # A selected row can also export a different passage of that same response.
    window.responses.setCurrentRow(0)
    cursor = window.detail.textCursor()
    highlight("🚀\nend\ntail")
    window.export.click()
    cursor.clearSelection()
    window.detail.setTextCursor(cursor)
    window.responses.setCurrentRow(-1)
    window.export.click()
    turns = store.load_turns(sid)
    assert [turn.visibility for turn in turns] == ["internal", "user", "user", "user"]
    assert [turn.text.split("\n\nTurn 1")[1].split("\n", 1)[1] for turn in turns[1:]] == [
        "first\xa0line\r\nsecond🚀", "🚀\rend\u2028tail", source,
    ]
    assert not store.load_turns(other)


def test_window_return_discard_and_pending_close(desktop, monkeypatch):
    app, windows, cfg, store, sid, _workspace = desktop
    release = Event()

    def execute(adapter, *, on_chunk, stop_event, **_):
        on_chunk("started")
        release.wait(3)
        return SessionTurnResult(False, text="interrupted", cancelled=True, complete=False,
                                 output_tokens=1, input_tokens=3, model_id=adapter.dispatch_model_id,
                                 provider="openai")
    monkeypatch.setattr(ProviderTurnAdapter, "execute_typed", execute)
    windows.launch(cfg)
    window = windows.active_window
    try:
        until(app, lambda: window.preview.toPlainText() == "started")
        window.pause.click()
        assert not window.finish.isEnabled()
        monkeypatch.setattr(WorkerWindow, "confirm_discard", lambda self: False)
        assert not window.close()
        assert windows.busy and window.discard.isEnabled()
        monkeypatch.setattr(WorkerWindow, "confirm_discard", lambda self: True)
        assert not window.close()
        assert windows.busy and window.isVisible()
        assert not window.discard.isEnabled()
    finally:
        release.set()
    until(app, lambda: not windows.busy)
    assert not windows._windows and not windows._timer.isActive()
    assert not store.load_turns(sid)
    assert store.get_session(sid).total_input_tokens == 3


@pytest.mark.parametrize("failure", ["construction", "startup"])
def test_failed_open_releases_single_slot_without_provider_request(desktop, monkeypatch, failure):
    _app, windows, cfg, store, sid, _workspace = desktop
    calls = []
    errors = []
    windows.status.connect(errors.append)

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic failure")

    if failure == "construction":
        monkeypatch.setattr("ui.qt_worker_windows.WorkerWindow", fail)
    else:
        monkeypatch.setattr("core.session.WorkerSession.start", fail)
    monkeypatch.setattr(ProviderTurnAdapter, "execute_typed", lambda *_a, **_k: calls.append(1))
    windows.launch(cfg)
    assert "synthetic failure" in errors[-1]
    assert not windows.busy and not windows._windows and not windows._timer.isActive()
    assert not calls and not store.load_turns(sid)


def test_close_confirmation_can_outlast_worker(desktop, monkeypatch):
    from dataclasses import replace

    app, windows, cfg, store, sid, _workspace = desktop
    release = Event()

    def execute(adapter, **_):
        release.wait(3)
        return SessionTurnResult(True, text="done", output_tokens=1, input_tokens=1,
                                 provider="openai", model_id=adapter.dispatch_model_id)
    monkeypatch.setattr(ProviderTurnAdapter, "execute_typed", execute)
    windows.launch(replace(cfg, max_bridge_turns=1))
    window = windows.active_window

    def confirm(self):
        release.set()
        until(app, lambda: not windows.busy)
        return True

    monkeypatch.setattr(WorkerWindow, "confirm_discard", confirm)
    assert window.close()
    assert not windows._windows and not windows._timer.isActive()
    assert len(store.load_turns(sid)) == 1
    assert store.load_turns(sid)[0].visibility == "internal"
