"""Exercise real legacy launch callbacks with disposable SQLite and no display or network."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

pytest.importorskip("tkinter")
from core.results import MissionResult
from core.types import ProgramSettings, ProviderName
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.provider_history import eligible_history
from ui.app import AppRunState, DualLLMWorkbench

ANSWER = "private response"
PICK = "  selected 🦉\t\r\nline\n "


@pytest.fixture
def desktop(tmp_path):
    with SqliteStore(tmp_path / "temporary.db") as db:
        svc = ConversationService(db)
        original = svc.new_session("Twin")
        other = db.new_session("Twin")
        wb = object.__new__(DualLLMWorkbench)
        wb._svc = svc
        wb._store = db
        wb._run_state = AppRunState.IDLE
        wb._worker_registry = {}
        wb._shutdown_flag = False
        wb._render_transcript = Mock()
        wb._set_status = Mock()
        wb._gather_config = Mock(return_value=ProgramSettings(
            enabled_providers=("ollama",), starter_provider=ProviderName.OLLAMA, ollama_model="fixture",
        ))
        wb._validate_provider = Mock(return_value=True)
        with (patch("ui.app.simpledialog.askstring", return_value="objective") as prompt,
              patch("ui.app.WorkerSession.start", autospec=True) as start,
              patch("ui.app.WorkerWindow") as window):
            yield SimpleNamespace(db=db, svc=svc, original=original, other=other, wb=wb,
                                  prompt=prompt, start=start, window=window)
        svc.close()


def launch(d):
    d.wb._launch_worker_session()
    d.start.assert_called_once()
    d.window.assert_called_once()
    _, worker, chunk, _ = d.window.call_args.args
    callbacks = SimpleNamespace(**d.window.call_args.kwargs)
    result = MissionResult(worker.session_id, chunk.chunk_id, chunk.objective, "COMPLETED",
                           True, False, transcript=("[operator] hidden", ANSWER, "Completed 1 turn"))
    return callbacks, result


@pytest.mark.parametrize("switch", ["none", "start", "before_export", "before_finish", "after_finish"])
def test_legacy_callbacks_stay_on_launch_parent(desktop, switch):
    d = desktop
    if switch == "start":
        d.start.side_effect = lambda worker: d.svc.load_session(d.other)
    cb, result = launch(d)
    run = result.session_id
    if switch == "before_export":
        d.svc.load_session(d.other)
    if switch == "after_finish":
        cb.on_complete(run, result)
        d.svc.load_session(d.other)
    cb.on_send_to_main(run, PICK)
    if switch == "before_finish":
        d.svc.load_session(d.other)
    if switch != "after_finish":
        cb.on_complete(run, result)
    assert d.wb._is_idle()
    assert not d.db.load_turns(d.other)
    assert d.svc.session_id == (d.original if switch == "none" else d.other)
    rows = d.db.load_turns(d.original)
    assert len(rows) == 2
    assert sorted((t.visibility, t.text) for t in rows) == [
        ("internal", f"[worker:{run}] {ANSWER}"), ("user", f"[from worker:{run}] {PICK}"),
    ]
    assert d.svc.get_transcript() == (rows if switch == "none" else [])
    assert not eligible_history(d.svc.load_session(d.original))


@pytest.mark.parametrize("switch", [False, True])
def test_legacy_deleted_parent_never_redirects_or_projects(desktop, switch):
    d = desktop
    cb, result = launch(d)
    if switch:
        d.svc.load_session(d.other)
    d.db.delete_session(d.original)
    d.wb._set_status.reset_mock()
    cb.on_send_to_main(result.session_id, PICK)
    cb.on_complete(result.session_id, result)
    assert d.wb._is_idle()
    assert not d.db.load_turns(d.other) and not d.svc.get_transcript()
    assert d.wb._set_status.call_count == 2


@pytest.mark.parametrize("end", ["cancel", "discard", "fail"])
def test_legacy_end_retires_callbacks_but_preserves_prior_export(desktop, end):
    d = desktop
    cb, result = launch(d)
    run = result.session_id
    cb.on_send_to_main(run, PICK)
    d.svc.load_session(d.other)
    if end == "cancel":
        cb.on_cancel(run)
    else:
        cb.on_complete(run, MissionResult(run, result.chunk_id, result.goal,
                                        "FAILED" if end == "fail" else "DISCARDED",
                                        False, end == "discard", transcript=(ANSWER,)))
    # A queued notification must not resurrect the retired worker.
    cb.on_send_to_main(run, "late")
    cb.on_complete(run, result)
    assert d.wb._is_idle() and not d.db.load_turns(d.other)
    assert [t.text for t in d.svc.load_session(d.original)] == [f"[from worker:{run}] {PICK}"]


def test_legacy_launch_refuses_parent_changed_in_modal_prompt(desktop):
    d = desktop

    def switch(*args, **kwargs):
        d.svc.load_session(d.other)
        return "objective"

    d.prompt.side_effect = switch
    d.wb._launch_worker_session()
    d.start.assert_not_called()
    assert d.wb._is_idle()


def test_legacy_commit_checks_write_before_projection(desktop):
    d = desktop
    cb, result = launch(d)
    d.db._db.execute("CREATE TEMP TRIGGER omit BEFORE INSERT ON turns BEGIN SELECT RAISE(IGNORE); END")
    cb.on_send_to_main(result.session_id, PICK)
    assert not d.svc.get_transcript() and not d.db.load_turns(d.original)
    d.db._db.execute("DROP TRIGGER omit")
    cb.on_send_to_main(result.session_id, PICK)
    assert len(d.svc.get_transcript()) == len(d.db.load_turns(d.original)) == 1


def test_legacy_fast_terminal_is_registered_before_window_poll(desktop):
    d = desktop

    def poll(parent, worker, chunk, profile, *, on_complete, **callbacks):
        result = MissionResult(worker.session_id, chunk.chunk_id, chunk.objective, "COMPLETED",
                               True, False, transcript=(ANSWER,))
        on_complete(worker.session_id, result)
        on_complete(worker.session_id, result)

    d.window.side_effect = poll
    launch(d)
    assert d.wb._is_idle()
    assert len(d.db.load_turns(d.original)) == 1


def test_legacy_window_wrong_or_closed_owner_cannot_send(desktop):
    d = desktop
    cb, result = launch(d)
    cb.on_send_to_main("unrelated-worker", PICK)
    assert not d.db.load_turns(d.original)
    cb.on_complete(result.session_id, result)
    d.wb._shutdown_flag = True
    cb.on_send_to_main(result.session_id, PICK)
    assert [t.visibility for t in d.db.load_turns(d.original)] == ["internal"]
