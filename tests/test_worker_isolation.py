"""Exercise private Worker completion and explicit selection at the provider boundary."""
from __future__ import annotations

import os
import time
from contextlib import contextmanager
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication

from core.types import ProgramSettings, ProviderName, SecretStr
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun
from ui.qt_turns import ManualTurns

LOCAL = ProgramSettings(
    enabled_providers=("ollama",), starter_provider=ProviderName.OLLAMA,
    ollama_model="fixture:latest", stream=False, max_bridge_turns=1,
)
CLOUD = ProgramSettings(
    enabled_providers=("openai",), openai_model="gpt-4o", openai_key=SecretStr("fixture"),
    stream=False, max_bridge_turns=1,
)
OBJECTIVE = "PRIVATE_GOAL_34"
INSTRUCTION = "PRIVATE_FOLLOWUP_89"
PICK = "  🌲PICK_24\r\nnext\t "
TAIL = "PRIVATE_TAIL_103"
SECOND = "SECOND_871"
PARENT = "PARENT_37"
INTERNAL = "INTERNAL_43"
DRAFT = "DRAFT_36"


@pytest.fixture
def worker_requests(monkeypatch):
    """Collect complete SDK / HTTP bodies produced by the actual adapters."""
    bodies = []

    def post(url, *, json, timeout):
        bodies.append(json)
        answer = [PICK + TAIL, SECOND, "neutral"][len(bodies) - 1]
        response = Mock()
        response.json.return_value = {
            "message": {"content": answer}, "done": True, "done_reason": "stop",
            "prompt_eval_count": 5, "eval_count": 3,
        }
        return response

    def create(**request):
        bodies.append(request)
        choice = SimpleNamespace(message=SimpleNamespace(content="neutral"), finish_reason="stop")
        return SimpleNamespace(choices=[choice], usage=SimpleNamespace(prompt_tokens=7, completion_tokens=2))

    fake = Mock()
    fake.return_value.chat.completions.create.side_effect = create
    monkeypatch.setattr("providers.openai_provider.OpenAI", fake)
    monkeypatch.setattr("providers.ollama_provider.httpx.post", post)
    return bodies


def messages(body):
    return "\n".join(m["content"] for m in body["messages"])


def wait_for(predicate, poll):
    deadline = time.monotonic() + 5
    while not predicate() and time.monotonic() < deadline:
        poll()
        time.sleep(0.002)
    assert predicate()


@contextmanager
def parent(path, parent_id=None):
    with SqliteStore(path) as db:
        svc = ConversationService(db)
        if parent_id is None:
            svc.new_session("Twin")
        else:
            svc.load_session(parent_id)
        try:
            yield db, svc
        finally:
            svc.close()


def start(db, svc, *, limit, cfg=LOCAL, history=False):
    seed = TranscriptManager(svc).get_committed_typed_turns()
    plan = plan_worker(cfg, db.get_session(svc.session_id), seed,
                       OBJECTIVE if cfg is LOCAL else "Another task",
                       include_parent_history=history, turn_limit=limit)
    run = WorkerRun(plan, plan.build_worker(), svc, db)
    run.worker.start()
    wait_for(lambda: run.snapshot().terminal or run.snapshot().can_resume, run.poll)
    return run


def dispatch(db, svc, path, *, draft=DRAFT, context=20):
    app = QApplication.instance() or QApplication([])
    cfg = replace(CLOUD, context_turns=context)
    if path.startswith("worker"):
        run = start(db, svc, limit=1, cfg=cfg, history=path == "worker_on")
        assert run.snapshot().can_export
        return
    controller = ManualTurns(svc, TranscriptManager(svc), db)
    try:
        if path == "send":
            controller.send(ProviderName.OPENAI, cfg, draft)
        elif path == "step":
            controller.bridge_step(cfg, draft)
        else:
            controller.bridge_auto(cfg, draft)
        wait_for(lambda: not controller.busy, app.processEvents)
    finally:
        controller.close()


@pytest.mark.parametrize("reopen", [False, True])
@pytest.mark.parametrize("path", ["send", "step", "auto", "worker_on", "worker_off"])
@pytest.mark.parametrize("end", ["finish", "excerpt_finish", "excerpt_cap", "excerpt_discard", "discard"])
def test_worker_privacy_at_request_boundary(tmp_path, worker_requests, reopen, path, end):
    file = tmp_path / "fixture.db"
    exported = end.startswith("excerpt")
    completed = not end.endswith("discard")
    with parent(file) as (db, svc):
        sid = svc.session_id
        svc.add_user_turn(PARENT)
        svc.add_system_turn(INTERNAL, visibility="internal")
        run = start(db, svc, limit=2 if end == "excerpt_cap" else 3)
        assert run.snapshot().can_resume
        if exported:
            assert run.export(selection=(0, len(PICK)))
            assert not run.export(selection=(0, len(PICK)))
        run.resume(INSTRUCTION)
        wait_for(lambda: run.snapshot().terminal or run.snapshot().can_resume, run.poll)
        assert len(worker_requests) == 2
        continuation = messages(worker_requests[1])
        assert all(continuation.count(marker) == 1 for marker in (PICK, TAIL, INSTRUCTION))
        assert PARENT not in continuation and INTERNAL not in continuation
        if not completed:
            run.discard()
        elif end != "excerpt_cap":
            run.finish()
        wait_for(lambda: run.snapshot().terminal, run.poll)
        assert run.snapshot().can_export == completed
        rows = db.load_turns(sid)[2:]
        assert [t.visibility for t in rows] == ["user"] * int(exported) + ["internal"] * int(completed)
        if completed:
            assert all(marker in rows[-1].text for marker in (PICK, TAIL, SECOND))
        if not reopen:
            dispatch(db, svc, path)
    if reopen:
        with parent(file, sid) as (db, svc):
            dispatch(db, svc, path)
    assert len(worker_requests) == 3
    wire = messages(worker_requests[-1])
    assert all(marker not in wire for marker in (OBJECTIVE, INSTRUCTION, TAIL, SECOND))
    assert wire.count(PICK) == int(exported and path != "worker_off")
    assert wire.count(PARENT) == wire.count(INTERNAL) == int(path != "worker_off")
    assert wire.count(DRAFT) == int(not path.startswith("worker"))
    if exported:
        assert rows[0].text.endswith(PICK)
        assert all(marker not in rows[0].text for marker in (OBJECTIVE, INSTRUCTION, TAIL, SECOND))


@pytest.mark.parametrize("reopen", [False, True])
@pytest.mark.parametrize("path", ["step", "auto"])
def test_hidden_only_history_cannot_supply_blank_bridge_input(tmp_path, worker_requests, path, reopen):
    def verify(db, svc):
        with pytest.raises(ValueError):
            dispatch(db, svc, path, draft=" ")
        assert len(worker_requests) == 1
        dispatch(db, svc, path)
        wire = messages(worker_requests[-1])
        assert len(worker_requests) == 2 and DRAFT in wire
        assert all(marker not in wire for marker in (OBJECTIVE, PICK, TAIL))

    file = tmp_path / "only.db"
    with parent(file) as (db, svc):
        sid = svc.session_id
        assert start(db, svc, limit=1).snapshot().can_export
        if not reopen:
            verify(db, svc)
    if reopen:
        with parent(file, sid) as (db, svc):
            verify(db, svc)


@pytest.mark.parametrize("path", ["send", "step", "auto", "worker_on"])
def test_hidden_completion_does_not_consume_history_window(tmp_path, worker_requests, path):
    file = tmp_path / "window.db"
    with parent(file) as (db, svc):
        sid = svc.session_id
        svc.add_system_turn(INTERNAL, visibility="internal")
        start(db, svc, limit=1)
    with parent(file, sid) as (db, svc):
        dispatch(db, svc, path, draft=DRAFT if path == "send" else "", context=2 if path == "send" else 1)
    wire = messages(worker_requests[-1])
    assert len(worker_requests) == 2 and wire.count(INTERNAL) == 1
    assert all(marker not in wire for marker in (OBJECTIVE, PICK, TAIL))


def test_distinct_ranges_and_latest_response_are_imported_once(tmp_path, worker_requests):
    file = tmp_path / "selections.db"
    with parent(file) as (db, svc):
        sid = svc.session_id
        run = start(db, svc, limit=2)
        run.resume(INSTRUCTION)
        wait_for(lambda: run.snapshot().terminal, run.poll)
        assert run.export(1, selection=(0, len(PICK)))
        assert run.export(1, selection=(len(PICK), len(PICK + TAIL)))
        assert run.export()
        assert not run.export(2, selection=(0, len(SECOND)))
        assert not run.export(1, selection=(0, len(PICK)))
    with parent(file, sid) as (db, svc):
        rows = db.load_turns(sid)
        assert [r.visibility for r in rows] == ["internal", "user", "user", "user"]
        assert all(r.text.endswith(s) for r, s in zip(rows[1:], (PICK, TAIL, SECOND), strict=True))
        dispatch(db, svc, "send")
    wire = messages(worker_requests[-1])
    assert OBJECTIVE not in wire and INSTRUCTION not in wire
    assert all(wire.count(marker) == 1 for marker in (PICK, TAIL, SECOND))


@pytest.mark.parametrize("reopen", [False, True])
@pytest.mark.parametrize("failure", ["timeout", "partial", "cancel"])
@pytest.mark.parametrize("exported", [False, True])
def test_failed_continuation_cannot_publish_private_content(
    tmp_path, monkeypatch, worker_requests, reopen, failure, exported,
):
    entered, release = Event(), Event()

    def interrupted_post(url, *, json, timeout):
        worker_requests.append(json)
        entered.set()
        if failure == "timeout":
            raise httpx.ReadTimeout("mock timeout")
        if failure == "cancel":
            assert release.wait(5)
        response = Mock()
        response.json.return_value = {
            "message": {"content": SECOND}, "done": True, "done_reason": "length",
            "prompt_eval_count": 3, "eval_count": 2,
        }
        return response

    def followup(db, svc):
        run = start(db, svc, limit=1, cfg=replace(LOCAL), history=True)
        assert run.snapshot().can_export

    file = tmp_path / "failed.db"
    with parent(file) as (db, svc):
        sid = svc.session_id
        svc.add_user_turn(PARENT)
        run = start(db, svc, limit=3)
        if exported:
            assert run.export(selection=(0, len(PICK)))
        with monkeypatch.context() as context:
            context.setattr("providers.ollama_provider.httpx.post", interrupted_post)
            run.resume(INSTRUCTION)
            try:
                assert entered.wait(5)
                if failure == "cancel":
                    run.discard()
            finally:
                release.set()
            wait_for(lambda: run.snapshot().terminal, run.poll)
        assert not run.snapshot().can_export
        assert [row.visibility for row in db.load_turns(sid)] == ["user"] * (1 + int(exported))
        if not reopen:
            followup(db, svc)
    if reopen:
        with parent(file, sid) as (db, svc):
            followup(db, svc)
    assert len(worker_requests) == 3
    wire = messages(worker_requests[2])
    assert all(marker not in wire for marker in (OBJECTIVE, INSTRUCTION, TAIL, SECOND))
    assert wire.count(PICK) == int(exported) and wire.count(PARENT) == 1
