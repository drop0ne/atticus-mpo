"""Exercise Auto's durable acknowledgement boundary against earlier receipt changes."""
from __future__ import annotations

import json
from dataclasses import replace
from unittest.mock import patch

import pytest

from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager
from tests.test_auto_spending import paid_response
from tests.test_qt_auto_turns import wait_until_idle
from tests.test_r4_budget import LOCAL, PAID, ManualTurns, QApplication

RECEIPTS = "SELECT * FROM audit_log WHERE action='bridge_auto.record_turn'"

# Keep the replacement internally consistent where possible. An isolated
# well-formed receipt is insufficient evidence of what this run committed.
CHANGES = {
    "missing": "DELETE FROM audit_log",
    "cost": "UPDATE audit_log SET after_state=json_set(after_state, '$.cost_usd', 0.0)",
    "run": """UPDATE audit_log SET worker_id='other', correlation_id='other',
              target_id='other:1', after_state=json_set(after_state, '$.run_id', 'other')""",
    "number": """UPDATE audit_log SET target_id=correlation_id||':9',
                 after_state=json_set(after_state, '$.turn_number', 9)""",
    "provider": "UPDATE audit_log SET after_state=json_set(after_state, '$.provider', 'gemini')",
    "model": "UPDATE audit_log SET after_state=json_set(after_state, '$.model_id', 'other')",
    "input": "UPDATE audit_log SET after_state=json_set(after_state, '$.input_tokens', 19999)",
    "output": "UPDATE audit_log SET after_state=json_set(after_state, '$.output_tokens', 1)",
    "completion": "UPDATE audit_log SET after_state=json_set(after_state, '$.complete', json('false'))",
    "order": "UPDATE audit_log SET id=NEW.id+1",
    "actor": "UPDATE audit_log SET actor='other'",
    "target_type": "UPDATE audit_log SET target_type='session'",
    "other_session": """INSERT INTO audit_log (timestamp_utc,correlation_id,session_id,worker_id,
                        actor,action,target_type,target_id,after_state)
                        SELECT timestamp_utc,correlation_id,'other',worker_id,
                        actor,action,target_type,target_id,after_state FROM audit_log""",
    "ambiguous": """UPDATE audit_log SET after_state='{"cost_usd":0,'||substr(after_state,2)""",
    "duplicate": """INSERT INTO audit_log (timestamp_utc,correlation_id,session_id,worker_id,
                    actor,action,target_type,target_id,after_state)
                    SELECT timestamp_utc,correlation_id,session_id,worker_id,
                    actor,action,target_type,target_id,after_state FROM audit_log""",
}


def change_first_receipt(db, fault, at_turn, reduce_total):
    """Capture the injected state inside the transaction to check for later repair."""
    change_total = "UPDATE sessions SET total_cost_usd=0.10 WHERE id=NEW.session_id;" if reduce_total else ""
    db.execute(f"CREATE TEMP TABLE injected AS {RECEIPTS} LIMIT 0")
    db.execute(f"""
        CREATE TEMP TRIGGER alter_prior AFTER INSERT ON audit_log
        WHEN NEW.action='bridge_auto.record_turn' AND NEW.target_id=NEW.correlation_id||':{at_turn}'
        BEGIN
            {CHANGES[fault]} WHERE action=NEW.action AND target_id=NEW.correlation_id||':1';
            SELECT CASE WHEN changes()<>1 THEN RAISE(ABORT, 'missing test target') END;
            {change_total}
            INSERT INTO injected {RECEIPTS};
        END""")


@pytest.mark.parametrize(("fault", "limit", "expected"), [
    ("clean", .15, 2), ("missing", .15, 2), ("cost", .15, 2),
    ("clean", 1., 3), *((fault, 1., 2) for fault in CHANGES),
    ("older", 1., 3), ("mixed", 1., 3), ("mixed-cost", 1., 2), ("reset", .15, 2),
])
def test_auto_checks_all_previously_acknowledged_turns(tmp_path, fault, limit, expected):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "auto.db"
    config = replace(PAID, max_spend_usd=limit, max_bridge_turns=4 if fault == "older" else 3)
    mixed = fault.startswith("mixed")
    if mixed:
        config = replace(config, enabled_providers=("openai", "ollama"), ollama_model=LOCAL.ollama_model)
    damage = {"older": "missing", "mixed-cost": "cost"}.get(fault, fault)
    damaged = damage in CHANGES
    reduce_total = damaged and limit == .15
    with (SqliteStore(path) as store, patch("providers.openai_provider.OpenAI") as sdk,
          patch("providers.ollama_provider.httpx.post") as local):
        cloud = sdk.return_value.chat.completions.create
        cloud.return_value = paid_response()
        local.return_value.json.return_value = {
            "done": True, "done_reason": "stop", "message": {"content": "local"},
            "prompt_eval_count": 5, "eval_count": 0,
        }
        svc = ConversationService(store)
        sid = svc.new_session("Auto evidence")
        ctl = ManualTurns(svc, TranscriptManager(svc), store)
        statuses = []
        ctl.status.connect(statuses.append)
        try:
            if fault == "reset":
                ctl.bridge_auto(config, "previous")
                wait_until_idle(app, ctl)
                assert cloud.call_count == 2
                svc.clear_transcript()
                cloud.reset_mock()
            if damaged:
                change_first_receipt(store._db, damage, expected, reduce_total)
            ctl.bridge_auto(config, "draft")
            worker = ctl._worker
            run = worker.session_id
            with (patch.object(worker, "acknowledge_turn", wraps=worker.acknowledge_turn) as acks,
                  patch.object(svc, "commit_auto_response", wraps=svc.commit_auto_response) as saves):
                wait_until_idle(app, ctl)
            if damaged:
                injected = store._db.execute("SELECT * FROM injected ORDER BY id").fetchall()
                assert injected
            assert (cloud.call_count, local.call_count) == (expected - int(mixed), int(mixed))
            assert saves.call_count == acks.call_count == expected
            for n, ack in enumerate(acks.call_args_list, 1):
                assert ack.args == (run, n, "ollama" if mixed and n == 2 else "openai")
                assert ack.kwargs["saved"] is True
                reason = ack.kwargs["stop_reason"]
                if n == expected and expected < config.max_bridge_turns:
                    assert "spend" in reason.lower() and reason in statuses[-1]
                else:
                    assert not reason
        finally:
            ctl.close()
            svc.close()

    with SqliteStore(path) as store:
        rows = store._db.execute(f"{RECEIPTS} ORDER BY id").fetchall()
        if damaged:
            assert rows == injected
        else:
            assert len(rows) == expected + (2 if fault == "reset" else 0)
        texts = ["local" if mixed and n == 2 else "paid" for n in range(1, expected + 1)]
        assert [t.text for t in store.load_turns(sid)] == ["draft", *texts]
        info = store.get_session(sid)
        assert info.total_input_tokens == 20_000 * cloud.call_count + 5 * local.call_count
        assert info.total_cost_usd == pytest.approx(.10 if reduce_total else .10 * cloud.call_count)
        # The latest charge is still intact even when a previous one was damaged.
        latest, = [json.loads(r["after_state"]) for r in rows if r["target_id"] == f"{run}:{expected}"]
        assert latest["complete"] and latest["cost_usd"] == (0 if texts[-1] == "local" else .10)
