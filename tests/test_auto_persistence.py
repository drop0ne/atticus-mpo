"""Bridge Auto acceptance uses a disposable schema-9 database."""

import json
from pathlib import Path

import pytest

from core.errors import PersistenceError
from core.types import ProviderName, Speaker
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService


def record(svc: ConversationService, sid: str, turn_number: int = 1) -> None:
    svc.commit_auto_response(
        sid, run_id="run-one", turn_number=turn_number, provider=ProviderName.GEMINI,
        model_id="dispatched-model", text="response", input_tokens=12, output_tokens=3,
        cost_usd=0.07, complete=True,
    )


def test_response_usage_identity_and_replay_after_reopen(tmp_path: Path) -> None:
    path = tmp_path / "auto.db"
    with SqliteStore(path) as db:
        svc = ConversationService(db)
        sid = svc.new_session("conversation")
        db.update_session_usage(sid, total_tokens=5, total_output_tokens=5, total_input_tokens=0,
                                total_cost_usd=0.01, total_tts_cost_usd=0.2, total_tts_input_tokens=7)
        svc.commit_auto_draft(sid, "question")
        record(svc, sid)
    with SqliteStore(path) as db:
        svc = ConversationService(db)
        svc.load_session(sid)
        with pytest.raises(PersistenceError, match="already"):
            record(svc, sid)
        assert [t.speaker for t in svc.get_transcript()] == [Speaker.USER, Speaker.GEMINI]
        assert svc.get_transcript() == db.load_turns(sid)
        usage = db.get_session(sid)
        assert usage is not None
        assert (usage.total_tokens, usage.total_input_tokens, usage.total_output_tokens) == (8, 12, 8)
        assert (usage.total_cost_usd, usage.total_tts_cost_usd) == (0.08, 0.2)
        assert usage.total_tts_input_tokens == 7
        receipts = db.audit.query(action="bridge_auto.record_turn", session_id=sid)
        assert len(receipts) == 1
        assert receipts[0]["worker_id"] == "run-one"
        state = json.loads(receipts[0]["after_state"])
        assert (state["turn_number"], state["provider"], state["model_id"]) == (1, "gemini", "dispatched-model")
        assert state["complete"] is True
        assert db.has_unpriced_auto_turns(sid) is False


@pytest.mark.parametrize("trigger", [
    "BEFORE INSERT ON turns",
    "BEFORE UPDATE OF total_tokens ON sessions",
    "BEFORE INSERT ON audit_log",
])
def test_failed_boundary_rolls_back_turn_receipt_and_usage(tmp_path: Path, trigger: str) -> None:
    path = tmp_path / "fault.db"
    with SqliteStore(path) as db:
        svc = ConversationService(db)
        sid = svc.new_session("conversation")
        svc.commit_auto_draft(sid, "question")
        db._db.execute(f"CREATE TRIGGER fail_write {trigger} BEGIN SELECT RAISE(FAIL, 'fault'); END")
        with pytest.raises(PersistenceError):
            record(svc, sid)
        assert [t.text for t in svc.get_transcript()] == ["question"]
    with SqliteStore(path) as db:
        assert [t.text for t in db.load_turns(sid)] == ["question"]
        info = db.get_session(sid)
        assert info is not None and info.total_cost_usd == 0 and info.total_tokens == 0
        assert not db.audit.query(action="bridge_auto.record_turn", session_id=sid)


def test_wrong_session_is_rejected_and_failed_draft_stays_out_of_memory(tmp_path: Path) -> None:
    with SqliteStore(tmp_path / "selection.db") as db:
        svc = ConversationService(db)
        old = svc.new_session("same")
        current = svc.new_session("same")
        with pytest.raises(PersistenceError):
            svc.commit_auto_draft(old, "wrong draft")
        with pytest.raises(PersistenceError):
            record(svc, old)
        db._db.execute("CREATE TRIGGER fail_draft BEFORE INSERT ON turns BEGIN SELECT RAISE(FAIL,'fault'); END")
        with pytest.raises(PersistenceError):
            svc.commit_auto_draft(current, "retry me")
        assert svc.get_transcript() == db.load_turns(old) == db.load_turns(current) == []


def test_partial_usage_unknowns_remain_distinguishable_after_reopen(tmp_path: Path) -> None:
    path = tmp_path / "partial.db"
    with SqliteStore(path) as db:
        svc = ConversationService(db)
        sid = svc.new_session("partial")
        svc.commit_auto_response(
            sid, run_id="run", turn_number=1, provider=ProviderName.OPENAI,
            model_id="gpt-4o", text="unfinished", input_tokens=None, output_tokens=None,
            cost_usd=None, complete=False,
        )
    with SqliteStore(path) as db:
        assert db.load_turns(sid)[0].text == "unfinished"
        receipt = json.loads(db.audit.query(action="bridge_auto.record_turn", session_id=sid)[0]["after_state"])
        assert (receipt["input_tokens"], receipt["output_tokens"], receipt["cost_usd"], receipt["complete"]) == (
            None, None, None, False,
        )
        assert db.has_unpriced_auto_turns(sid)
        db.clear_session_turns(sid)
        assert not db.has_unpriced_auto_turns(sid)


def test_empty_response_records_usage_without_inserting_transcript_text(tmp_path: Path) -> None:
    with SqliteStore(tmp_path / "empty.db") as db:
        svc = ConversationService(db)
        sid = svc.new_session("empty")
        result = svc.commit_auto_response(
            sid, run_id="run", turn_number=1, provider=ProviderName.OLLAMA,
            model_id="model", text="", input_tokens=15, output_tokens=0,
            cost_usd=0.0, complete=False,
        )
        assert result is None and svc.get_transcript() == db.load_turns(sid) == []
        info = db.get_session(sid)
        assert info is not None and info.total_input_tokens == 15
        assert not db.has_unpriced_auto_turns(sid)


def test_legacy_output_counts_survive_first_auto_completion(tmp_path: Path) -> None:
    with SqliteStore(tmp_path / "legacy.db") as db:
        svc = ConversationService(db)
        sid = svc.new_session("legacy")
        svc.commit_result_turn(ProviderName.OPENAI, "legacy reply", token_count=9)
        record(svc, sid)
        info = db.get_session(sid)
        assert info is not None
        assert info.total_tokens == info.total_output_tokens == 12
        assert info.total_input_tokens == 12


def test_two_connections_cannot_record_the_same_completion(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "overlap.db"
    with SqliteStore(path) as db:
        sid = db.new_session("race")

    ready = Barrier(2)

    def submit() -> str:
        with SqliteStore(path) as db:
            svc = ConversationService(db)
            svc.load_session(sid)
            ready.wait(timeout=10)
            try:
                record(svc, sid)
            except PersistenceError as exc:
                return exc.message
        return "saved"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(submit) for _ in range(2)]
        assert {r.result(timeout=15) for r in results} == {"saved", "This Bridge Auto turn was already recorded."}

    with SqliteStore(path) as db:
        assert len(db.load_turns(sid)) == 1
        info = db.get_session(sid)
        assert info is not None and info.total_cost_usd == 0.07
