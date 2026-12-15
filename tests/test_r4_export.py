"""Exercise the actual desktop and shared file/clipboard export boundaries."""
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from core.results import MissionResult
from core.types import ProviderName, Role, Speaker, Turn
from core.worker_delivery import WorkerDelivery, WorkerIdentity, text_hash
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.formatting import format_transcript, format_transcript_markdown
from services.provider_history import eligible_history
from services.transcript_export import TranscriptExportService

PASSAGE = "  🌲\tPICKED\r\n\n\n尾\t  "
SOURCE = "UNSELECTED" + PASSAGE + "UNSELECTED"
TK_VISIBLE = "[from worker:123456789abc] Sent from Tk"
HISTORICAL = "Worker abcdef012345 · ollama/local\nObjective: LEGACY_PRIVATE\n\nTurn 1\nOTHER"


def seed(svc):
    sid = svc.new_session("Fixture", "Parent objective")
    svc.add_user_turn("Ordinary question")
    svc.add_system_turn("INTERNAL_NOTE", visibility="internal")
    svc.add_system_turn(TK_VISIBLE)
    svc.add_system_turn(HISTORICAL)
    owner = WorkerIdentity(sid, "abcdef123456", "chunk", "ollama", "local", "PRIVATE_GOAL")
    svc.record_worker_usage(
        sid, run_id=owner.run_id, turn_number=1, provider=ProviderName.OLLAMA, model_id=owner.model_id,
        input_tokens=2, output_tokens=1, cost_usd=0.0, complete=True, owner=owner, source=SOURCE,
    )
    result = MissionResult(
        owner.run_id, owner.chunk_id, owner.objective, "COMPLETED", True, False,
        metrics={"turns_completed": 1, "provider": owner.provider, "model_id": owner.model_id,
                 "worker_sources": (text_hash(SOURCE),)},
    )
    start = SOURCE.index(PASSAGE)
    for proof in (WorkerDelivery(owner, (SOURCE,), 1, (start, start + len(PASSAGE))),
                  WorkerDelivery(owner, (SOURCE,), result=result)):
        key, body = proof.render()
        assert svc.handoff_worker_output(sid, run_id=owner.run_id, handoff_id=key,
                                         text=body, internal=proof.internal, delivery=proof)
    return sid


@pytest.fixture(params=["live", "reopened"])
def conversation(tmp_path, request):
    path = tmp_path / "synthetic.db"
    with SqliteStore(path) as db:
        svc = ConversationService(db)
        sid = seed(svc)
        before = db.load_turns(sid)
        assert len(before) == 6 and SOURCE in before[-1].text
        if request.param == "live":
            yield db, svc
        svc.close()
    with SqliteStore(path) as db:
        if request.param == "reopened":
            svc = ConversationService(db)
            svc.load_session(sid)
            yield db, svc
            svc.close()
        assert db.load_turns(sid) == before


def check_document(document):
    for marker in ("PRIVATE_GOAL", "UNSELECTED", "INTERNAL_NOTE", "LEGACY_PRIVATE"):
        assert marker not in document
    assert document.count("Ordinary question") == document.count(TK_VISIBLE) == 1
    assert document.count(PASSAGE) == document.count("PICKED") == 1


def check_file(path, jsonl):
    raw = path.read_bytes().decode("utf-8")
    if jsonl:
        rows = [json.loads(line) for line in raw.splitlines()]
        assert len(rows) == 3 and all(row["visibility"] == "user" for row in rows)
        assert all("worker_origin" not in row for row in rows)
        check_document("".join(row["text"] for row in rows))
    else:
        assert "Parent objective" in raw
        check_document(raw)


@pytest.mark.parametrize("method", ["export_md", "export_jsonl", "_copy_transcript_markdown"])
def test_tk_file_menu_and_clipboard(conversation, tmp_path, method):
    pytest.importorskip("tkinter")
    from ui.app import DualLLMWorkbench

    db, svc = conversation
    wb = MagicMock(spec=DualLLMWorkbench)
    wb._store, wb._svc = db, svc
    wb._gather_config.return_value = SimpleNamespace(objective="Parent objective")
    wb._transcript_export = TranscriptExportService()
    target = tmp_path / "export"
    with patch("ui.app.filedialog.asksaveasfilename", return_value=str(target)):
        getattr(DualLLMWorkbench, method)(wb)
    if method == "_copy_transcript_markdown":
        wb.clipboard_append.assert_called_once()
        check_document(wb.clipboard_append.call_args.args[0])
    else:
        check_file(target, method == "export_jsonl")


@pytest.mark.parametrize("method", ["export_markdown", "export_jsonl"])
def test_store_file_export_enforces_visibility_for_direct_callers(conversation, tmp_path, method):
    db, svc = conversation
    path = tmp_path / "export"
    turns = svc.get_transcript()
    if method == "export_markdown":
        db.export_markdown(path, turns, "Parent objective")
    else:
        db.export_jsonl(path, turns)
    check_file(path, method == "export_jsonl")
    assert "turns=3" in db.audit.query(action="transcript." + method)[0]["detail"]


def test_qt_saved_transcript_export(conversation, tmp_path):
    pytest.importorskip("PySide6.QtWidgets")
    from ui.qt_workbench import QtWorkbench

    db, svc = conversation
    wb = SimpleNamespace(store=db, service=svc, session_config=SimpleNamespace(objective="Parent objective"))
    path = tmp_path / "qt.md"
    QtWorkbench.export_markdown(wb, path)
    check_file(path, False)


def test_export_policy_is_distinct_from_display_and_provider_context(conversation):
    _, svc = conversation
    turns = svc.get_transcript()
    assert any(t.text == "INTERNAL_NOTE" for t in eligible_history(turns))
    assert all(t.text != TK_VISIBLE for t in eligible_history(turns))
    assert SOURCE in format_transcript(turns, include_internal=True)
    check_document(format_transcript_markdown(turns))
    check_document(TranscriptExportService().to_markdown(turns))


def test_export_rejects_changed_or_private_worker_turns_but_keeps_user_quotes(conversation):
    _, svc = conversation
    visible, private = svc.get_transcript()[-2:]
    turns = [replace(private, visibility="user"), replace(visible, text="MUTATED"),
             Turn(Speaker.USER, Role.USER, "[worker:abcdef123456] user quotation")]
    document = format_transcript_markdown(turns)
    assert "user quotation" in document
    assert "MUTATED" not in document and "PRIVATE_GOAL" not in document


def test_authorized_selection_preserves_complete_source_range(conversation):
    _, svc = conversation
    visible = svc.get_transcript()[-2]
    assert visible.text.endswith(PASSAGE)
    assert PASSAGE in format_transcript_markdown([visible])


@pytest.mark.parametrize("method", ["export_md", "export_jsonl", "_copy_transcript_markdown"])
def test_tk_private_only_never_prompts_for_a_file_or_replaces_clipboard(method):
    pytest.importorskip("tkinter")
    from ui.app import DualLLMWorkbench

    wb = MagicMock(spec=DualLLMWorkbench)
    wb._svc = MagicMock()
    wb._svc.get_transcript.return_value = [
        Turn(Speaker.SYSTEM, Role.SYSTEM, "PRIVATE", visibility="internal"),
    ]
    wb._transcript_export = TranscriptExportService()
    wb._gather_config.return_value = SimpleNamespace(objective="")
    with (patch("ui.app.messagebox.showinfo"),
          patch("ui.app.filedialog.asksaveasfilename", return_value="") as save):
        getattr(DualLLMWorkbench, method)(wb)
    save.assert_not_called()
    wb.clipboard_clear.assert_not_called()
    wb.clipboard_append.assert_not_called()
