"""An invalid stream cannot authorize a finalized Worker response."""
from __future__ import annotations

import json
import threading
import time
from unittest.mock import patch

import pytest

from core.types import ProgramSettings, ProviderName
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.manual_turn import build_turn_adapter
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun

LOCAL = ProgramSettings(enabled_providers=("ollama",), starter_provider=ProviderName.OLLAMA,
                        ollama_model="fixture:latest", stream=True, max_bridge_turns=1)
PREVIEW = '{"message":{"content":"preview"},"done":false}'
PRIVATE = "PRIVATE_BROKEN_BODY"
MALFORMED = '{"message":"' + PRIVATE
STOP = {"done": True, "done_reason": "stop", "message": {"content": ""},
        "prompt_eval_count": 5, "eval_count": 3}


@pytest.mark.parametrize("frames", [
    [MALFORMED, json.dumps(STOP)],
    [json.dumps(dict(STOP, error=PRIVATE))],
    [json.dumps({"error": PRIVATE}), json.dumps(STOP)],
    ["[]", json.dumps(STOP)],
    ['{"message":{"other":"x"},"done":false}', json.dumps(STOP)],
    ['{"message":{"content":"","content":"x"},"done":false}', json.dumps(STOP)],
    ['{"message":{"content":""},"done":false,"metadata":NaN}', json.dumps(STOP)],
    ['{"message":{"content":false},"done":false}', json.dumps(STOP)],
    [json.dumps({"message": {"content": chr(0xD800)}, "done": False}), json.dumps(STOP)],
    ['{"unexpected":"shape"}', json.dumps(STOP)],
    ['{"done":"no","message":{"content":""}}', json.dumps(STOP)],
    [MALFORMED, '{"done":false,"message":{"content":"ignore"}}', json.dumps(STOP)],
], ids=["broken-line", "error-with-stop", "error-before-stop", "wrong-root", "missing-content",
        "duplicate-key", "non-json-number", "wrong-content", "bad-unicode",
        "unknown-object", "wrong-flag", "later-content"])
def test_invalid_stream_never_imports_or_exports_preview(tmp_path, frames, caplog):
    path = tmp_path / "worker.db"
    with SqliteStore(path) as store, patch("providers.ollama_provider.httpx.stream") as http:
        http.return_value.__enter__.return_value.iter_lines.return_value = [PREVIEW, *frames]
        service = ConversationService(store)
        sid = service.new_session("local")
        plan = plan_worker(LOCAL, store.get_session(sid), (), "fixture")
        run = WorkerRun(plan, plan.build_worker(), service, store)
        run.worker.start()
        deadline = time.monotonic() + 5
        while not run.snapshot().terminal and time.monotonic() < deadline:
            run.poll()
            time.sleep(.002)
        run.poll()
        snap = run.snapshot()
        assert snap.terminal and snap.state == "FAILED"
        assert not snap.can_export and not snap.can_retry
        assert len(snap.responses) == 1 and snap.responses[0].text == "preview"
        assert not snap.responses[0].complete
        with pytest.raises(ValueError):
            run.export()
        assert not service.get_transcript() and http.call_count == 1
        assert PRIVATE not in caplog.text and PRIVATE not in snap.message
        service.close()
    with SqliteStore(path) as reopened:
        assert not reopened.load_turns(sid)
        rows = reopened.audit.query(action="worker.record_usage", session_id=sid)
        assert len(rows) == 1
        state = json.loads(rows[0]["after_state"])
        assert (state["input_tokens"], state["output_tokens"]) == (5, 3)
        assert not state["complete"] and state["source_sha256"] is None
        parent = reopened.get_session(sid)
        assert (parent.total_input_tokens, parent.total_output_tokens) == (5, 3)


@pytest.mark.parametrize("typed", [True, False])
def test_malformed_stream_body_is_never_logged(caplog, typed):
    adapter = build_turn_adapter(ProviderName.OLLAMA, LOCAL, ())
    with patch("providers.ollama_provider.httpx.stream") as http:
        http.return_value.__enter__.return_value.iter_lines.return_value = [PREVIEW, MALFORMED, json.dumps(STOP)]
        result = (adapter.execute_typed(history=(), objective="fixture") if typed else
                  adapter(system_prompt="test", transcript_context=(), objective="fixture"))
    assert PRIVATE not in caplog.text and PRIVATE not in result.error
    assert not result.success and not result.complete


@pytest.mark.parametrize("terminal", [STOP, {k: v for k, v in STOP.items() if k != "message"}])
def test_empty_terminal_fragment_finishes_a_valid_stream(terminal):
    with patch("providers.ollama_provider.httpx.stream") as http:
        http.return_value.__enter__.return_value.iter_lines.return_value = [PREVIEW, " ", json.dumps(terminal)]
        result = build_turn_adapter(ProviderName.OLLAMA, LOCAL, ()).execute_typed(history=(), objective="fixture")
    assert result.success and result.complete and result.text == "preview"
    assert (result.input_tokens, result.output_tokens) == (5, 3)


def test_cancel_while_draining_invalid_stream_keeps_usage():
    stop = threading.Event()

    def frames():
        yield PREVIEW
        yield MALFORMED
        stop.set()
        yield json.dumps(STOP)
        pytest.fail("Cancellation did not stop the stream")

    chunks = []
    with patch("providers.ollama_provider.httpx.stream") as http:
        http.return_value.__enter__.return_value.iter_lines.side_effect = frames
        result = build_turn_adapter(ProviderName.OLLAMA, LOCAL, ()).execute_typed(
            history=(), objective="fixture", on_chunk=chunks.append, stop_event=stop,
        )
    assert result.cancelled and not result.complete and chunks == ["preview"]
    assert (result.input_tokens, result.output_tokens) == (5, 3)


@pytest.mark.parametrize("side", ["prompt_eval_count", "eval_count"])
def test_bad_trailer_measurement_does_not_displace_known_count(side):
    first = dict(json.loads(PREVIEW), **{side: STOP[side]})
    last = dict(STOP, **{side: "invalid"})
    with patch("providers.ollama_provider.httpx.stream") as http:
        http.return_value.__enter__.return_value.iter_lines.return_value = [json.dumps(first), json.dumps(last)]
        result = build_turn_adapter(ProviderName.OLLAMA, LOCAL, ()).execute_typed(history=(), objective="fixture")
    assert result.success and result.complete
    assert (result.input_tokens, result.output_tokens) == (5, 3)
    assert result.metrics["output_tokens_known"] is True


@pytest.mark.parametrize("override", [
    {"complete": "false"}, {"success": "false"}, {"cancelled": 0}, {"metrics": None}, {"metrics": []},
])
def test_malformed_executor_terminal_reconciles_without_delivery(tmp_path, override):
    from dataclasses import replace

    from core.session_executor import SessionTurnResult
    from services.session_turn_adapter import ProviderTurnAdapter

    result = SessionTurnResult(True, text="preview", input_tokens=5, output_tokens=3,
                               provider="ollama", model_id=LOCAL.ollama_model)
    with (SqliteStore(tmp_path / "typed.db") as db,
          patch.object(ProviderTurnAdapter, "execute_typed", return_value=replace(result, **override)) as dispatch):
        service = ConversationService(db)
        sid = service.new_session("fixture")
        plan = plan_worker(LOCAL, db.get_session(sid), (), "fixture")
        run = WorkerRun(plan, plan.build_worker(), service, db)
        run.worker.start()
        deadline = time.monotonic() + 5
        while not run.snapshot().terminal and time.monotonic() < deadline:
            run.poll()
            time.sleep(.002)
        assert run.snapshot().state == "FAILED" and not run.snapshot().can_export
        assert not db.load_turns(sid) and dispatch.call_count == 1
        rows = db.audit.query(action="worker.record_usage", session_id=sid)
        assert len(rows) == 1
        state = json.loads(rows[0]["after_state"])
        assert (state["input_tokens"], state["output_tokens"], state["complete"]) == (5, 3, False)
        service.close()
