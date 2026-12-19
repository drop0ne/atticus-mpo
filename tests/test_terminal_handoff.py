"""A result may be consumed while the publishing thread is still inside put()."""
from contextlib import closing
from queue import Queue
from threading import Event

import pytest

from core.errors import PersistenceError
from core.types import ProviderName
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.viewmodel import WorkbenchViewModel
from tests.fakes import FakeProvider
from tests.test_integration import _await_terminal_message, _make_config

FIRST, SECOND = ProviderName.OPENAI, ProviderName.ANTHROPIC


@pytest.fixture
def service(tmp_path):
    with SqliteStore(tmp_path / "handoff.db") as db, closing(ConversationService(db)) as svc:
        svc.new_session("handoff")
        yield svc, db


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("early", [False, True], ids=["joined", "published"])
def test_viewmodel_can_continue_as_soon_as_terminal_is_visible(monkeypatch, service, stream, early):
    svc, db = service
    arrived, release, inside, respond, timeout = (Event() for _ in range(5))
    order = []

    class Results(Queue):
        def put_nowait(self, msg):
            super().put_nowait(msg)
            if msg["type"] != "stream_chunk" and not arrived.is_set():
                arrived.set()
                if not release.wait(5):
                    timeout.set()

    def dispatch(key, option, **kwargs):
        order.append(option.provider)
        if option.provider == SECOND:
            inside.set()
            if not respond.wait(5):
                timeout.set()
        return FakeProvider(option.provider.value)

    monkeypatch.setattr("services.conversation_service.create_provider", dispatch)
    output = Results()
    vm = WorkbenchViewModel(config=_make_config(stream=stream))
    vm.start_auto_bridge(2)
    vm.begin_request(FIRST)
    svc.request_turn(FIRST, vm.config, output)
    first = svc._worker
    try:
        assert arrived.wait(5)
        if not early:
            release.set()
            first.join(5)
            assert not first.is_alive()
        msg = _await_terminal_message(output)
        assert msg["provider"] == FIRST
        assert msg["type"] == ("stream_done" if stream else "result")
        svc.commit_result_turn(FIRST, msg["text"], msg["token_count"])
        decision = vm.on_provider_success(FIRST, msg["text"], msg["token_count"], vm.config.stop_phrase)
        assert decision.continue_auto and decision.next_provider == SECOND
        vm.begin_request(SECOND)
        svc.request_turn(SECOND, vm.config, output)
        second = svc._worker
        assert second is not first and inside.wait(5)
        release.set()
        first.join(5)
        assert not first.is_alive() and svc.busy
        # A real overlapping request is still excluded. The previous
        # publisher cannot release this turn's history guard.
        svc.request_turn(FIRST, vm.config, output)
        assert svc._worker is second
        with pytest.raises(PersistenceError):
            db.clear_session_turns(svc.session_id)
    finally:
        release.set()
        respond.set()
        first.join(5)
        svc._worker.join(5)
    assert not timeout.is_set() and not svc.busy and not second.is_alive()
    assert order == [FIRST, SECOND]
    last = _await_terminal_message(output)
    assert last["type"] == msg["type"] and last["provider"] == SECOND
    assert output.empty()
    db.clear_session_turns(svc.session_id)


@pytest.mark.parametrize("outcome", ["missing", "duplicate", "late-error", "stop", "normal"])
def test_stream_returns_one_terminal_after_provider_cleanup(monkeypatch, service, outcome):
    svc, _ = service
    at_end, finish, timed_out = Event(), Event(), Event()
    q = Queue()

    class Stream(FakeProvider):
        def generate_stream(self, *, on_done, stop_event, **kwargs):
            if outcome != "missing":
                on_done("response", 3)
            at_end.set()
            if not finish.wait(5):
                timed_out.set()
            if outcome == "duplicate":
                on_done("second", 2)
            if outcome == "late-error":
                raise RuntimeError("terminal failure")
            if outcome == "stop":
                assert stop_event.is_set()

    monkeypatch.setattr("services.conversation_service.create_provider", lambda *a, **k: Stream("fake"))
    svc.request_turn(FIRST, _make_config(stream=True), q)
    try:
        assert at_end.wait(5)
        assert svc.busy and q.empty()
        if outcome == "stop":
            svc.stop()
    finally:
        finish.set()
        svc._worker.join(5)
    assert not svc.busy and not timed_out.is_set() and not svc._worker.is_alive()
    assert q.get_nowait()["type"] == ("stream_done" if outcome in {"stop", "normal"} else "error")
    assert q.empty()


@pytest.mark.parametrize("capacity", [1, 2, 10])
def test_preview_chunks_leave_room_for_the_terminal(monkeypatch, service, capacity):
    svc, _ = service
    q = Queue(maxsize=capacity)
    fake = FakeProvider("first", chunk_size=1)
    monkeypatch.setattr("services.conversation_service.create_provider", lambda *a, **k: fake)
    svc.request_turn(FIRST, _make_config(stream=True), q)
    svc._worker.join(5)
    assert not svc.busy and not svc._worker.is_alive()
    items = [q.get_nowait() for _ in range(q.qsize())]
    assert all(m["type"] == "stream_chunk" for m in items[:-1])
    assert items[-1]["type"] == "stream_done" and items[-1]["text"] == "first call 1"


def test_full_queue_refused_before_dispatch(monkeypatch, service):
    svc, db = service
    q = Queue(maxsize=1)
    q.put_nowait("previous")
    fake = FakeProvider("unused")
    monkeypatch.setattr("services.conversation_service.create_provider", lambda *a, **k: fake)
    with pytest.raises(ValueError, match="queue"):
        svc.request_turn(FIRST, _make_config(), q)
    assert not svc.busy and fake._calls == 0
    db.clear_session_turns(svc.session_id)
