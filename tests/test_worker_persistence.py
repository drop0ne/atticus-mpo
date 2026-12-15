"""Interactive workers bill their original parent even when their staged text is discarded."""

import json

import pytest

from core.errors import PersistenceError
from core.results import MissionResult
from core.types import ProviderName, Speaker
from core.worker_delivery import WorkerDelivery, WorkerIdentity, text_hash
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService


def owner(parent):
    return WorkerIdentity(parent, "worker-id", "chunk-id", "openai", "dispatched", "private")


def account(svc, parent, *, number=1, inputs=7, outputs=3, cost=0.25, complete=True):
    return svc.record_worker_usage(
        parent, run_id="worker-id", turn_number=number, provider=ProviderName.OPENAI,
        model_id="dispatched", input_tokens=inputs, output_tokens=outputs, cost_usd=cost, complete=complete,
        owner=owner(parent), source="finalized" if complete else None,
    )


def send(svc, parent, *, internal=False, text=None, key=None):
    completed = MissionResult("worker-id", "chunk-id", "private", "COMPLETED", True, False,
                              metrics={"turns_completed": 1, "provider": "openai", "model_id": "dispatched",
                                       "worker_sources": (text_hash("finalized"),)})
    proof = WorkerDelivery(owner(parent), ("finalized",), None if internal else 1,
                           result=completed if internal else None)
    expected_key, content = proof.render()
    return svc.handoff_worker_output(parent, run_id="worker-id", handoff_id=key or expected_key,
                                     text=text or content, internal=internal, delivery=proof)


def test_worker_completions_replay_after_reopen_without_billing_twice(tmp_path):
    path = tmp_path / "worker.db"
    with SqliteStore(path) as db:
        svc = ConversationService(db)
        parent = svc.new_session("same name")
        svc.commit_result_turn(ProviderName.GEMINI, "older reply", token_count=8)
        selected = svc.new_session("same name")
        assert account(svc, parent)
        assert len(db.load_turns(parent)) == 1
        assert send(svc, parent)
        assert send(svc, parent, internal=True)
        assert svc.session_id == selected
        assert svc.get_transcript() == db.load_turns(selected) == []

    with SqliteStore(path) as db:
        svc = ConversationService(db)
        svc.load_session(parent)
        assert not account(svc, parent)
        assert not send(svc, parent)
        assert not send(svc, parent, internal=True, key="accidental-new-finalization-id")
        with pytest.raises(PersistenceError, match="Conflicting"):
            account(svc, parent, inputs=8)
        with pytest.raises(PersistenceError, match="Conflicting"):
            send(svc, parent, text="different export")
        with pytest.raises(PersistenceError, match="different parent"):
            account(svc, selected, number=2)
        with pytest.raises(PersistenceError, match="different parent"):
            send(svc, selected)
        assert len(svc.get_transcript()) == 3
        assert [(t.speaker, t.visibility, t.token_count) for t in db.load_turns(parent)[1:]] == [
            (Speaker.SYSTEM, "user", 0), (Speaker.SYSTEM, "internal", 0),
        ]
        state = db.get_session(parent)
        assert (state.total_tokens, state.total_output_tokens, state.total_input_tokens, state.total_cost_usd) == (
            11, 11, 7, 0.25,
        )
        assert db.get_session(selected).total_tokens == 0
        assert len(db.audit.query(action="worker.record_usage", session_id=parent)) == 1
        assert not db.audit.query(action="bridge_auto.record_turn", session_id=parent)


def test_unknown_worker_spend_blocks_later_budget_and_keeps_partial_private(tmp_path):
    with SqliteStore(tmp_path / "partial.db") as db:
        svc = ConversationService(db)
        parent = svc.new_session("original")
        assert account(svc, parent, outputs=None, cost=None, complete=False)
        assert db.has_unpriced_auto_turns(parent)
        assert not db.load_turns(parent)
        state = db.get_session(parent)
        assert state.total_input_tokens == 7 and state.total_tokens == 0
        data = json.loads(db.audit.query(action="worker.record_usage", session_id=parent)[0]["after_state"])
        assert (data["input_tokens"], data["output_tokens"], data["cost_usd"], data["complete"]) == (7, None, None, False)
        assert (data["provider"], data["model_id"], data["turn_number"]) == ("openai", "dispatched", 1)
        db.clear_session_turns(parent)
        assert not db.has_unpriced_auto_turns(parent)


@pytest.mark.parametrize("point", ["BEFORE UPDATE OF total_tokens ON sessions", "BEFORE INSERT ON audit_log"])
def test_usage_rollback_includes_receipt_and_all_totals(tmp_path, point):
    with SqliteStore(tmp_path / "fault.db") as db:
        svc = ConversationService(db)
        parent = svc.new_session("original")
        db._db.execute(f"CREATE TRIGGER fail_account {point} BEGIN SELECT RAISE(FAIL,'fault'); END")
        with pytest.raises(PersistenceError):
            account(svc, parent)
        assert not db.audit.query(action="worker.record_usage", session_id=parent)
        assert db.get_session(parent).total_cost_usd == 0
        db._db.execute("DROP TRIGGER fail_account")
        assert account(svc, parent)
        assert db.get_session(parent).total_cost_usd == 0.25


def test_handoff_failure_retains_usage_rolls_back_receipt_and_memory(tmp_path):
    with SqliteStore(tmp_path / "fault.db") as db:
        svc = ConversationService(db)
        parent = svc.new_session("original")
        assert account(svc, parent)
        db._db.execute("CREATE TRIGGER fail_turn BEFORE INSERT ON turns BEGIN SELECT RAISE(FAIL,'fault'); END")
        with pytest.raises(PersistenceError):
            send(svc, parent)
        assert not db.audit.query(action="worker.export", session_id=parent)
        assert db.get_session(parent).total_cost_usd == 0.25
        assert svc.get_transcript() == db.load_turns(parent) == []
        db._db.execute("DROP TRIGGER fail_turn")
        assert send(svc, parent)
        assert svc.get_transcript() == db.load_turns(parent)
        assert not send(svc, parent)
        assert len(svc.get_transcript()) == 1


def test_deleted_parent_stops_accounting_and_handoff_without_redirect(tmp_path):
    with SqliteStore(tmp_path / "delete.db") as db:
        svc = ConversationService(db)
        parent = svc.new_session("same name")
        account(svc, parent)
        selected = svc.new_session("same name")
        db.delete_session(parent)
        with pytest.raises(PersistenceError, match="removed"):
            account(svc, parent, number=2)
        with pytest.raises(PersistenceError, match="removed"):
            send(svc, parent, internal=True)
        assert not db.load_turns(selected)
        assert db.get_session(selected).total_tokens == 0


def test_confirmed_replay_reconciles_projection_after_lost_confirmation(tmp_path):
    path = tmp_path / "replay.db"
    with SqliteStore(path) as original_store, SqliteStore(path) as recovery_store:
        original = ConversationService(original_store)
        parent = original.new_session("same")
        account(original, parent)
        recovery = ConversationService(recovery_store)
        recovery.load_session(parent)
        assert send(original, parent)
        assert not recovery.get_transcript()
        assert not send(recovery, parent)
        assert recovery.get_transcript() == recovery_store.load_turns(parent)
        assert len(recovery.get_transcript()) == 1


def test_concurrent_duplicate_worker_delivery_bills_once_and_imports_once(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "race.db"
    with SqliteStore(path) as db:
        parent = db.new_session("worker")
    ready = Barrier(2)

    def finish():
        with SqliteStore(path) as db:
            svc = ConversationService(db)
            ready.wait(timeout=10)
            return account(svc, parent), send(svc, parent, internal=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [pool.submit(finish) for _ in range(2)]
        charges, imports = zip(*(f.result(timeout=15) for f in tasks), strict=True)
    assert sum(charges) == sum(imports) == 1
    with SqliteStore(path) as db:
        assert len(db.load_turns(parent)) == 1
        assert db.get_session(parent).total_cost_usd == 0.25
