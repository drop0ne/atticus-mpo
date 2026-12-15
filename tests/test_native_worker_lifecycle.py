"""Drive the headless owner across real parent, usage and handoff boundaries."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from core.errors import PersistenceError
from core.events import OUTPUT_CHUNK, TURN_COMPLETED, TURN_STARTED, SessionEvent
from core.results import MissionResult
from core.session import SessionState
from core.types import ProviderName
from core.worker_delivery import WorkerIdentity, text_hash
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.worker_run import WorkerRun


@pytest.fixture
def lifecycle(tmp_path):
    with SqliteStore(tmp_path / "parent.db") as store:
        svc = ConversationService(store)
        parent = svc.new_session("Same name")
        other = svc.new_session("Same name")
        worker = Mock(session_id="test-run", state=SessionState.RUNNING)
        worker.get_result.return_value = None
        queued = []
        def drain():
            events = list(queued)
            queued.clear()
            for e in events:
                e.payload.setdefault('parent_id', parent)
                e.payload.setdefault('chunk_id', 'chunk')
            return events
        worker.drain_events.side_effect = drain
        plan = NS(parent_id=parent, provider=ProviderName.OPENAI, model_id="gpt-5.4",
                  turn_limit=3, max_spend_usd=None, objective="Audit")
        plan.bind = Mock(return_value=WorkerIdentity(parent, "test-run", "chunk", "openai", "gpt-5.4", "Audit"))
        run = WorkerRun(plan, worker, svc, store)
        yield run, worker, queued, svc, store, parent, other
        svc.close()


def event(kind, n=1, **extra):
    return SessionEvent("test-run", kind, payload={
        "turn_number": n, "provider": "openai", "model_id": "gpt-5.4", **extra,
    })


def turn(n=1, text="final", complete=True):
    return [event(TURN_STARTED, n), event(OUTPUT_CHUNK, n, chunk_number=1, streaming=True, text="preview"),
            event(TURN_COMPLETED, n, text=text, input_tokens=3, output_tokens=2, complete=complete)]


def completed(success=True, discarded=False, turns=1):
    return MissionResult("test-run", "chunk", "Audit", "COMPLETED" if success else "FAILED",
                         success, discarded, transcript=("seed that must not be imported",),
                         metrics={"turns_completed": turns, "provider": "openai", "model_id": "gpt-5.4",
                                  "worker_sources": tuple(map(text_hash, ("final", "second")[:turns]))})


def test_parent_handoff_finalized_only_no_replays(lifecycle):
    run, worker, q, svc, db, sid, other = lifecycle
    start, chunk, done = turn()
    q.extend([SessionEvent("foreign", TURN_COMPLETED), start, chunk, chunk, done, done])
    worker.state = SessionState.PAUSED_FOR_OPERATOR
    run.poll()
    assert not db.load_turns(sid)
    assert run.snapshot().responses[0].text == "final"
    assert run.export(1)
    assert not run.export()
    run.resume("another turn")
    assert run.snapshot().instructions == ("another turn",)
    q.extend(turn(2, "second"))
    worker.get_result.return_value = completed(turns=2)
    run.poll()
    run.poll()
    assert run.snapshot().terminal
    assert run.export()
    assert not run.export(1)
    imported = db.load_turns(sid)
    assert [t.visibility for t in imported] == ["user", "internal", "user"]
    assert "final" in imported[0].text and "second" not in imported[0].text
    assert "final" in imported[1].text and "second" in imported[1].text
    assert "second" in imported[2].text
    assert all("preview" not in t.text and "seed that" not in t.text for t in imported)
    assert db.get_session(sid).total_input_tokens == 6
    assert not db.load_turns(other)
    assert not svc.get_transcript()


def test_export_ranges_use_canonical_text_and_durable_parent_receipts(lifecycle, tmp_path):
    run, worker, queued, svc, db, parent, other = lifecycle
    text = "😀 RESPONSE\nfirst\nnext\nfirst\nnext\nEND"
    excerpt = "first\nnext"
    first = text.index(excerpt)
    second = text.rindex(excerpt)
    selection = (first, first + len(excerpt))
    queued.extend(turn(text=text))
    worker.state = SessionState.PAUSED_FOR_OPERATOR
    run.poll()

    assert run.export(1, selection=selection)
    assert not run.export(1, selection=selection)
    assert run.export(selection=(second, second + len(excerpt)))
    assert run.export(selection=(0, len(text)))
    assert not run.export()
    assert not svc.get_transcript() and not db.load_turns(other)

    with SqliteStore(tmp_path / "parent.db") as reopened:
        rows = reopened.load_turns(parent)
        assert [r.visibility for r in rows] == ["user", "user", "user"]
        assert all(r.text.endswith("\n" + excerpt) and "RESPONSE" not in r.text for r in rows[:2])
        assert rows[2].text.endswith("\n" + text)
        receipts = reopened.audit.query(action="worker.export", session_id=parent)
        assert {r["target_id"] for r in receipts} == {
            f"response-1:range:{first}:{first + len(excerpt)}",
            f"response-1:range:{second}:{second + len(excerpt)}", "response-1",
        }
        assert reopened.get_session(parent).total_input_tokens == 3


def test_export_rejects_invalid_ranges_and_unfinalized_text(lifecycle):
    run, worker, queued, _svc, db, parent, _other = lifecycle
    queued.extend(turn(text="A B"))
    run.poll()
    with pytest.raises(ValueError, match="stable boundary"):
        run.export(1, selection=(0, 1))
    worker.state = SessionState.PAUSED_FOR_OPERATOR
    for invalid in [(-1, 2), (1, 1), (3, 1), (1, 4), (False, 1), (1, 2)]:
        with pytest.raises(ValueError):
            run.export(1, selection=invalid)
    with pytest.raises(ValueError, match="finalized"):
        run.export(2, selection=(0, 1))
    assert not db.load_turns(parent)


@pytest.mark.parametrize("end", ["failed", "discarded", "late-discard", "incomplete"])
def test_only_success_imports_and_discard_still_bills(lifecycle, end):
    run, worker, q, _svc, db, sid, _other = lifecycle
    q.extend(turn(complete=end != "incomplete"))
    worker.get_result.return_value = completed(end in ("late-discard", "incomplete"), end == "discarded")
    if end == "late-discard":
        run.discard()
    run.poll()
    assert run.snapshot().terminal
    assert run.snapshot().responses[0].text == "final"
    assert not run.snapshot().can_export
    assert not db.load_turns(sid)
    assert db.get_session(sid).total_output_tokens == 2


@pytest.mark.parametrize("bad", [
    event(OUTPUT_CHUNK, chunk_number=2, streaming=True, text="gap"),
    event(TURN_COMPLETED, model_id="foreign-model"),
    event(TURN_STARTED, n=3),
    event(TURN_COMPLETED, complete=True, text=object()),
])
def test_protocol_fault_cancels_and_preserves_owner(lifecycle, bad):
    run, worker, q, _svc, db, sid, _other = lifecycle
    q.extend([event(TURN_STARTED), bad])
    run.poll()
    assert run.snapshot().message
    worker.cancel_and_discard.assert_called_once()
    worker.get_result.return_value = completed()
    run.poll()
    assert run.snapshot().terminal and not run.snapshot().can_export
    assert not db.load_turns(sid)


def test_rolled_back_usage_blocks_continuation_and_merge(lifecycle, monkeypatch):
    run, worker, q, svc, db, sid, _other = lifecycle
    monkeypatch.setattr(svc, "record_worker_usage", Mock(side_effect=PersistenceError("disk full")))
    q.extend(turn())
    worker.get_result.return_value = completed()
    run.poll()
    worker.acknowledge_worker_turn.assert_called_once_with("test-run", 1, "openai",
                                                          usage_saved=False, stop_reason="disk full")
    assert "disk full" in run.snapshot().message
    assert not run.snapshot().responses[0].usage_saved
    assert not db.load_turns(sid)
    assert db.get_session(sid).total_output_tokens == 0


def test_deleted_parent_keeps_stage_and_never_redirects(lifecycle):
    run, worker, q, svc, db, sid, other = lifecycle
    q.extend(turn())
    run.poll()
    db.delete_session(sid)
    worker.state = SessionState.PAUSED_FOR_OPERATOR
    with pytest.raises(PersistenceError):
        run.export()
    with pytest.raises(PersistenceError):
        run.export(1, selection=(0, 2))
    with pytest.raises(PersistenceError):
        run.resume("should not dispatch")
    worker.send_instruction.assert_not_called()
    worker.get_result.return_value = completed()
    run.poll()
    assert "remains staged" in run.snapshot().message
    assert not db.load_turns(other)
    assert not svc.get_transcript()


def test_unknown_spend_blocks_resume_before_mailbox(lifecycle):
    run, worker, q, _svc, _db, _sid, _other = lifecycle
    run.plan.max_spend_usd = 1.0
    q.extend([event(TURN_STARTED), event(TURN_COMPLETED, complete=True, text="answer",
                                        input_tokens=None, output_tokens_known=False)])
    run.poll()
    stop = worker.acknowledge_worker_turn.call_args.kwargs["stop_reason"]
    assert "Cannot evaluate" in stop
    worker.state = SessionState.PAUSED_FOR_OPERATOR
    with pytest.raises(ValueError, match="Cannot evaluate"):
        run.resume("continue")
    worker.send_instruction.assert_not_called()
