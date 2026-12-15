"""Follow two actual worker wire requests through staging, receipts, handoff and reopen."""
from __future__ import annotations

import time
from unittest.mock import Mock

from core.types import ProgramSettings, ProviderName, Role, Speaker, Turn
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun


def test_interactive_worker_keeps_parent_and_typed_wire_across_resume(tmp_path, monkeypatch):
    calls = []
    answers = ["First worker result [[DONE]]", "Second worker result"]

    def post(url, *, json, timeout):
        calls.append(json)
        assert len(calls) <= 2
        response = Mock()
        response.json.return_value = {
            "done": True, "done_reason": "stop", "message": {"content": answers[len(calls) - 1]},
            "prompt_eval_count": 5, "eval_count": 3,
        }
        return response

    monkeypatch.setattr("providers.ollama_provider.httpx.post", post)
    config = ProgramSettings(enabled_providers=("ollama",), starter_provider=ProviderName.OLLAMA,
                             ollama_model="fixture:latest", stream=False)
    path = tmp_path / "roundtrip.db"
    with SqliteStore(path) as store:
        parent = store.new_session("Twin", "parent objective")
        other = store.new_session("Twin", "unrelated objective")
        store.append_turn(parent, Turn(Speaker.GEMINI, Role.ASSISTANT, "prior-parent-turn"))
        conversation = ConversationService(store)
        history = tuple(conversation.load_session(parent))
        plan = plan_worker(config, store.get_session(parent), history, "private worker objective",
                           model_id="selected:latest", include_parent_history=True, turn_limit=3)
        worker = plan.build_worker()
        run = WorkerRun(plan, worker, conversation, store)

        def wait_for(predicate):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                run.poll()
                if predicate(run.snapshot()):
                    return
                time.sleep(0.005)
            raise AssertionError(run.snapshot())

        worker.start()
        try:
            wait_for(lambda s: s.can_resume)
            assert len(calls) == 1
            assert len(store.load_turns(parent)) == 1
            conversation.load_session(other)
            assert run.export()
            run.resume("Refine the result")
            wait_for(lambda s: len(s.responses) == 2 and s.can_finish)
            run.finish()
            wait_for(lambda s: s.terminal)
            assert run.snapshot().can_export
            assert not conversation.get_transcript()
        finally:
            run.discard()
            conversation.close()

    assert len(calls) == 2
    for body in calls:
        assert body["model"] == "selected:latest"
        wire = "\n".join(m["content"] for m in body["messages"])
        assert "private worker objective" in wire and wire.count("prior-parent-turn") == 1
    assert calls[1]["messages"][-2:] == [
        {"role": "assistant", "content": f"[ollama] {answers[0]}"},
        {"role": "user", "content": "Refine the result"},
    ]
    with SqliteStore(path) as store:
        rows = store.load_turns(parent)
        assert [r.visibility for r in rows] == ["user", "user", "internal"]
        assert rows[1].speaker == rows[2].speaker == Speaker.SYSTEM
        assert answers[0] in rows[1].text and answers[1] not in rows[1].text
        assert all(rows[2].text.count(a) == 1 for a in answers)
        assert not store.load_turns(other)
        session = store.get_session(parent)
        assert session and (session.total_input_tokens, session.total_output_tokens) == (10, 6)
