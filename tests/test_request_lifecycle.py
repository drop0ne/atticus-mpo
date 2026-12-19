"""Same-file desktop guards, terminal draining and measured cancellation."""

from __future__ import annotations

import os
import time
from contextlib import closing
from dataclasses import replace
from fractions import Fraction
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from core.errors import PersistenceError
from core.types import ProgramSettings, ProviderName, SecretStr
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.cost_service import CostService
from services.transcript_manager import TranscriptManager
from services.viewmodel import WorkbenchViewModel

CFG = ProgramSettings(
    enabled_providers=("openai",), starter_provider=ProviderName.OPENAI,
    openai_key=SecretStr("offline"), openai_model="gpt-4o", stream=False,
    max_spend_usd=0.05, max_bridge_turns=1,
)
MARKER = "old conversation marker"


@pytest.fixture
def desktop(tmp_path):
    path = tmp_path / "history.db"
    with SqliteStore(path) as store, SqliteStore(path) as peer, closing(ConversationService(store)) as svc:
        sid = svc.new_session("same")
        svc.add_user_turn(MARKER)
        with patch("providers.openai_provider.OpenAI") as sdk:
            yield SimpleNamespace(store=store, peer=peer, sid=sid, svc=svc, path=path, sdk=sdk)


def barrier(d, phase):
    reached, resume = Event(), Event()
    create = d.sdk.return_value.chat.completions.create

    def wait():
        reached.set()
        assert resume.wait(8)

    def constructor(**_):
        if phase == "constructor":
            wait()
        return d.sdk.return_value

    def respond(**_):
        if phase == "response":
            wait()
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="final reply"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=20_000, completion_tokens=0),
        )

    d.sdk.side_effect = constructor
    create.side_effect = respond
    return reached, resume, create


def check_charge(d):
    with SqliteStore(d.path) as reopened:
        info = reopened.get_session(d.sid)
        assert (info.total_input_tokens, info.total_output_tokens, info.total_cost_usd) == (20_000, 0, 0.10)
        assert reopened.verified_spend(d.sid) == Fraction(1, 10)
        reopened.clear_session_turns(d.sid)
    assert not d.peer.load_turns(d.sid)


@pytest.fixture
def app():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def drain(app, window, worker):
    end = time.monotonic() + 6
    while window.turns.busy or worker.get_result() is None:
        assert time.monotonic() < end
        app.processEvents()
    app.processEvents()


@pytest.mark.parametrize("route", ["send", "step", "auto"])
@pytest.mark.parametrize("action", ["stop", "close", "finish"])
@pytest.mark.parametrize("phase", ["constructor", "response"])
def test_native_history_guard_and_measured_result(app, desktop, route, action, phase):
    from ui.qt_workbench import QtWorkbench

    d = desktop
    reached, resume, create = barrier(d, phase)
    w = QtWorkbench(d.store, CFG)
    w.show()
    w.pane.composer.setPlainText("next")
    getattr(w.pane, route + "_button").click()
    worker = w.turns._worker
    try:
        assert reached.wait(5)
        assert create.call_count == int(phase == "response")
        if action == "close":
            assert not w.close()
            assert not w.close()
            assert not w._closed
        if action == "stop":
            w.pane.stop_button.click()
        assert w.turns.busy
        with pytest.raises(PersistenceError):
            d.peer.clear_session_turns(d.sid)
    finally:
        resume.set()
        drain(app, w, worker)
        w.close()
    assert w._closed
    assert create.call_count == 1
    assert MARKER in str(create.call_args.kwargs["messages"])
    assert worker.get_result().discarded == (action != "finish")
    if action != "finish" and route != "auto":
        assert [t.text for t in d.peer.load_turns(d.sid)] == [MARKER, "next"]
    check_charge(d)


def tk_workbench(d):
    pytest.importorskip("tkinter")
    from ui.app import DualLLMWorkbench

    # Keep the real launcher, result consumer and close path. No display required.
    w = object.__new__(DualLLMWorkbench)
    w.tk = None
    w._store, w._svc = d.store, d.svc
    w._transcript_mgr = TranscriptManager(d.svc)
    w._cost_service = CostService()
    w._vm = WorkbenchViewModel(config=CFG)
    w._vm.on_session_loaded(d.store.get_session(d.sid), d.svc.get_transcript())
    w._shutdown_flag = False
    w._active_session = w._session_poll_job = w._tts_service = None
    w._worker_registry = {}
    w._gather_config = Mock(return_value=CFG)
    w._require_idle = Mock(return_value=True)
    w._read_view_input = Mock(return_value=SimpleNamespace(auto_turns=1))
    w.input_text = Mock()
    w.input_text.get.return_value = "next"
    for name in ("_set_run_state", "_render_transcript", "_render_active_tail", "_set_status",
                 "_refresh_cost_dashboard", "_update_token_label", "_flush_pending_save",
                 "last_metrics_var", "after", "after_cancel", "destroy"):
        setattr(w, name, Mock())
    return w


@pytest.mark.parametrize("route", ["send_to_openai", "bridge_step", "bridge_auto"])
@pytest.mark.parametrize("action", ["stop", "close", "finish"])
@pytest.mark.parametrize("phase", ["constructor", "response"])
def test_tk_history_guard_and_measured_result(desktop, route, action, phase):
    d = desktop
    w = tk_workbench(d)
    reached, resume, create = barrier(d, phase)
    getattr(w, route)()
    worker = w._active_session
    try:
        assert reached.wait(5)
        assert create.call_count == int(phase == "response")
        if action == "close":
            w._shutdown()
            w._shutdown()
            w.destroy.assert_not_called()
        if action == "stop":
            w.stop_auto()
        with pytest.raises(PersistenceError):
            d.peer.clear_session_turns(d.sid)
    finally:
        resume.set()
        worker._thread.join(6)
    assert worker.get_result().discarded == (action != "finish")
    with pytest.raises(PersistenceError):
        d.peer.clear_session_turns(d.sid)
    w._poll_active_session()
    assert w._active_session is None
    assert create.call_count == 1
    assert MARKER in str(create.call_args.kwargs["messages"])
    if action == "close":
        w.destroy.assert_called_once()
    else:
        with patch("ui.app.messagebox.showwarning"):
            getattr(w, route)()
        assert w._active_session is None and create.call_count == 1
    replies = [t.text for t in d.peer.load_turns(d.sid) if t.text == "final reply"]
    assert len(replies) == int(action == "finish")
    check_charge(d)


@pytest.mark.parametrize("route", ["send_to_openai", "bridge_step", "bridge_auto"])
def test_tk_start_failure_releases_guard(desktop, route):
    d = desktop
    w = tk_workbench(d)
    with patch("ui.app.WorkerSession.start", side_effect=RuntimeError("start refused")) as start:
        with pytest.raises(RuntimeError, match="start refused"):
            getattr(w, route)()
        start.assert_called_once()
    assert w._active_session is None
    d.sdk.assert_not_called()
    assert d.peer.verified_spend(d.sid) == 0
    d.peer.clear_session_turns(d.sid)


@pytest.mark.parametrize("outcome", ["cancel", "error"])
def test_native_stream_keeps_partial_and_measured_trailer(app, desktop, outcome):
    from ui.qt_workbench import QtWorkbench

    d = desktop
    emitted, resume = Event(), Event()

    def chunks():
        yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="preview"), finish_reason=None)])
        emitted.set()
        assert resume.wait(6)
        yield SimpleNamespace(choices=[], usage=SimpleNamespace(prompt_tokens=20_000, completion_tokens=0))
        if outcome == "error":
            raise RuntimeError("failed after trailer")

    d.sdk.return_value.chat.completions.create.return_value = chunks()
    w = QtWorkbench(d.store, replace(CFG, stream=True))
    w.pane.composer.setPlainText("next")
    w.pane.send_button.click()
    worker = w.turns._worker
    try:
        assert emitted.wait(5)
        if outcome == "cancel":
            w.pane.stop_button.click()
    finally:
        resume.set()
        drain(app, w, worker)
        w.close()
    assert [t.text for t in d.peer.load_turns(d.sid)] == [MARKER, "next", "preview"]
    check_charge(d)


@pytest.mark.parametrize("route", ["send", "step", "auto"])
def test_selection_change_cannot_redirect_usage(app, desktop, route):
    from ui.qt_workbench import QtWorkbench

    d = desktop
    reached, resume, create = barrier(d, "response")
    w = QtWorkbench(d.store, CFG)
    w.pane.composer.setPlainText("next")
    getattr(w.pane, route + "_button").click()
    worker = w.turns._worker
    try:
        assert reached.wait(5)
        other = w.service.new_session("same")
        w.turns._poll()
        with pytest.raises(PersistenceError):
            d.peer.clear_session_turns(d.sid)
    finally:
        resume.set()
        drain(app, w, worker)
        w.close()
    assert create.call_count == 1
    assert not d.peer.load_turns(other)
    assert d.peer.verified_spend(other) == 0
    assert [t.text for t in d.peer.load_turns(d.sid)] == [MARKER, "next"]
    if d.peer.verified_spend(d.sid) is None:
        d.peer.retry_response_usage(d.sid)
    check_charge(d)


@pytest.mark.parametrize("route", ["send_to_openai", "bridge_step", "bridge_auto"])
def test_tk_terminal_published_just_after_drain(desktop, route):
    d = desktop
    w = tk_workbench(d)
    reached, resume, create = barrier(d, "response")
    getattr(w, route)()
    worker = w._active_session
    assert reached.wait(5)
    original = worker.drain_events

    def drain_then_finish():
        events = original()
        resume.set()
        worker._thread.join(6)
        assert worker.get_result().success
        return events

    with patch.object(worker, "drain_events", side_effect=drain_then_finish) as intervention:
        w._poll_active_session()
    intervention.assert_called_once()
    assert w._active_session is worker
    with pytest.raises(PersistenceError):
        d.peer.clear_session_turns(d.sid)
    w._poll_active_session()
    assert w._active_session is None
    assert [t.text for t in d.peer.load_turns(d.sid)] == [MARKER, "next", "final reply"]
    assert create.call_count == 1
    check_charge(d)


@pytest.mark.parametrize("route", ["send_to_openai", "bridge_step", "bridge_auto"])
def test_tk_constructor_failure_does_not_invent_usage(desktop, route):
    d = desktop
    w = tk_workbench(d)
    d.sdk.side_effect = RuntimeError("before request")
    with patch("ui.app.messagebox.showerror"):
        getattr(w, route)()
        if w._active_session is not None:
            w._active_session._thread.join(6)
            w._poll_active_session()
    assert w._active_session is None
    d.sdk.assert_called_once()
    d.sdk.return_value.chat.completions.create.assert_not_called()
    assert d.peer.verified_spend(d.sid) == 0
    d.peer.clear_session_turns(d.sid)


@pytest.mark.parametrize("route", ["send_to_openai", "bridge_step", "bridge_auto"])
def test_active_request_protects_parent_from_peer_deletion(desktop, route):
    d = desktop
    w = tk_workbench(d)
    reached, resume, create = barrier(d, "constructor")
    getattr(w, route)()
    worker = w._active_session
    try:
        assert reached.wait(5)
        create.assert_not_called()
        other = d.peer.new_session("same")
        d.peer.delete_session(other)
        assert d.peer.get_session(other) is None
        with pytest.raises(PersistenceError):
            d.peer.delete_session(d.sid)
    finally:
        resume.set()
        worker._thread.join(6)
    w._poll_active_session()
    assert create.call_count == 1
    assert MARKER in str(create.call_args.kwargs["messages"])
    assert d.peer.verified_spend(d.sid) == Fraction(1, 10)
    d.peer.delete_session(d.sid)
    assert d.peer.get_session(d.sid) is None


def test_peer_deletion_before_history_capture_refuses_start(desktop):
    d = desktop
    d.peer.delete_session(d.sid)
    with pytest.raises(PersistenceError):
        d.store.hold_manual(d.sid)
    d.sdk.assert_not_called()
