"""Exercise Ollama NDJSON on actual HTTPX byte streams, without network transport."""
import json
import threading
import time
from contextlib import closing
from unittest.mock import patch

import httpx
import pytest

from core.types import ProviderName
from core.worker_delivery import text_hash
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.manual_turn import build_turn_adapter
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun
from tests.test_r4_stream import LOCAL, PREVIEW, STOP

STOP_BYTES = json.dumps(STOP).encode()
PRIVATE = b"PRIVATE_CORRUPT_FRAME"


def transport(parts):
    request = httpx.Request("POST", "http://fixture.invalid/api/chat")
    response = httpx.Response(200, request=request, content=parts)
    return patch("providers.ollama_provider.httpx.stream", return_value=closing(response))


def split_bytes(body):
    return (body[i:i + 1] for i in range(len(body)))


@pytest.mark.parametrize("eol", [b"\n", b"\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize("suffix,expected", [
    (b"\xff", None), (b"\xf0\x9f" + PRIVATE, None), (b"\xc0\x80", None),
    ("\ufffd".encode(), "\ufffd"), ("\u2028".encode(), "\u2028"),
    ("🌲\u0085\u2029".encode(), "🌲\u0085\u2029"),
], ids=["invalid", "truncated", "overlong", "literal-replacement", "line-separator", "unicode"])
def test_worker_receipt_uses_strict_utf8_records(tmp_path, caplog, eol, suffix, expected):
    preview = PREVIEW.encode().replace(b"preview", b"preview" + suffix)
    wire = preview + eol + STOP_BYTES + eol
    body = wire if eol == b"\n" else split_bytes(wire)
    path = tmp_path / "framing.db"
    with SqliteStore(path) as store, transport(body) as http:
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
        assert snap.terminal and http.call_count == 1
        assert PRIVATE.decode() not in caplog.text and PRIVATE.decode() not in snap.message
        if expected is None:
            assert snap.state == "FAILED" and not snap.can_export and not snap.can_retry
            assert not snap.responses[0].complete and not snap.responses[0].text
            with pytest.raises(ValueError):
                run.export()
            assert not service.get_transcript()
        else:
            assert snap.state == "COMPLETED" and snap.can_export
            assert snap.responses[0].text == "preview" + expected
            assert run.export()
        service.close()
    with SqliteStore(path) as db:
        receipts = db.audit.query(action="worker.record_usage", session_id=sid)
        assert len(receipts) == 1
        row = json.loads(receipts[0]["after_state"])
        assert (row["input_tokens"], row["output_tokens"]) == (5, 3)
        assert row["complete"] is (expected is not None)
        assert row["source_sha256"] == (None if expected is None else text_hash("preview" + expected))
        parent = db.get_session(sid)
        assert (parent.total_input_tokens, parent.total_output_tokens) == (5, 3)
        turns = db.load_turns(sid)
        if expected is None:
            assert not turns
        else:
            assert [t.visibility for t in turns] == ["internal", "user"]
            assert all(t.text.endswith("preview" + expected) for t in turns)


@pytest.mark.parametrize("end", [b"", b"\n"])
def test_corrupt_terminal_record_cannot_promote_intact_preview(end, caplog):
    preview = json.loads(PREVIEW)
    preview.update(prompt_eval_count=5, eval_count=3)
    terminal = STOP_BYTES.replace(b'""', b'"' + PRIVATE + b'\xff"')
    chunks = []
    with transport(split_bytes(json.dumps(preview).encode() + b"\n" + terminal + end)):
        result = build_turn_adapter(ProviderName.OLLAMA, LOCAL, ()).execute_typed(
            history=(), objective="fixture", on_chunk=chunks.append,
        )
    assert not result.success and not result.complete and chunks == ["preview"]
    assert (result.input_tokens, result.output_tokens) == (5, 3)
    assert PRIVATE.decode() not in caplog.text and PRIVATE.decode() not in result.error


def test_ollama_lone_cr_is_not_a_record_boundary():
    with transport(PREVIEW.encode() + b"\r" + STOP_BYTES + b"\n"):
        result = build_turn_adapter(ProviderName.OLLAMA, LOCAL, ()).execute_typed(history=(), objective="fixture")
    assert not result.success and not result.complete


def test_cancellation_keeps_already_received_trailer_measurements():
    stop = threading.Event()

    def parts():
        yield PREVIEW.encode() + b"\n"
        yield b'{"message":{"content":"\xff"},"done":false}\r\n'
        stop.set()
        yield STOP_BYTES + b"\r\n"
        pytest.fail("Read beyond cancellation")

    chunks = []
    with transport(parts()):
        result = build_turn_adapter(ProviderName.OLLAMA, LOCAL, ()).execute_typed(
            history=(), objective="fixture", on_chunk=chunks.append, stop_event=stop,
        )
    assert result.cancelled and not result.complete and chunks == ["preview"]
    assert (result.input_tokens, result.output_tokens) == (5, 3)
