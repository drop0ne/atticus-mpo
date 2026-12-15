"""Negative controls at the native Worker owner, source and transaction boundaries."""
import json
import time
from dataclasses import replace
from unittest.mock import patch

import pytest

from core.errors import PersistenceError
from core.types import ProgramSettings, ProviderName
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun

P = ProviderName.OLLAMA
CFG = ProgramSettings(enabled_providers=("ollama",), starter_provider=P, ollama_model="local",
                      stream=False, max_bridge_turns=3)


@pytest.fixture
def setup(tmp_path):
    with SqliteStore(tmp_path / "private.db") as db, patch("providers.ollama_provider.httpx.post") as post:
        svc = ConversationService(db)
        sid = svc.new_session("Twin")
        other = db.new_session("Twin")
        post.return_value.json.return_value = {
            "message": {"content": "final answer"}, "done": True, "done_reason": "stop",
            "prompt_eval_count": 5, "eval_count": 3,
        }
        plan = plan_worker(CFG, db.get_session(sid), (), "private goal")
        yield db, svc, sid, other, plan, post
        svc.close()


def poll(run, condition):
    end = time.monotonic() + 5
    while not condition() and time.monotonic() < end:
        run.poll()
        time.sleep(.003)
    assert condition()


def launch(db, svc, plan):
    run = WorkerRun(plan, plan.build_worker(), svc, db)
    run.worker.start()
    poll(run, lambda: run.snapshot().can_finish)
    return run


@pytest.mark.parametrize("change", ["swap", "parent", "model", "objective", "limit", "deleted"])
def test_owner_rejects_wrong_plan_before_dispatch(setup, change):
    db, svc, sid, other, plan, post = setup
    worker = plan.build_worker()
    if change == "deleted":
        db.delete_session(sid)
        wrong = plan
    else:
        wrong = {
            "swap": plan_worker(CFG, db.get_session(other), (), "second"),
            "parent": replace(plan, parent_id=other),
            "model": replace(plan, model_id="different"),
            "objective": replace(plan, objective="wrong"),
            "limit": replace(plan, turn_limit=1),
        }[change]
    with pytest.raises((ValueError, PersistenceError)):
        WorkerRun(wrong, worker, svc, db)
    assert not post.called and not db.load_turns(other)


def charge(svc, sid, complete=True):
    return svc.record_worker_usage(sid, run_id="fixture", turn_number=1, provider=P, model_id="local",
                                   input_tokens=5, output_tokens=3, cost_usd=0, complete=complete)


@pytest.mark.parametrize("complete", [False, True])
@pytest.mark.parametrize("key", ["response-1", "response-2", "response-1:range:1:4", "complete"])
def test_usage_alone_never_authorizes_unverified_text(setup, key, complete):
    db, svc, sid, *_ = setup
    charge(svc, sid, complete)
    with pytest.raises(PersistenceError):
        svc.handoff_worker_output(sid, run_id="fixture", handoff_id=key, text="untrusted", internal=key=="complete")
    assert not db.load_turns(sid) and not svc.get_transcript()


@pytest.mark.parametrize("point", ["INSERT ON audit_log", "UPDATE OF total_input_tokens ON sessions"])
def test_ignored_usage_writes_are_rolled_back(setup, point):
    db, svc, sid, *_ = setup
    db._db.execute(f"CREATE TEMP TRIGGER omit BEFORE {point} BEGIN SELECT RAISE(IGNORE); END")
    with pytest.raises(PersistenceError):
        charge(svc, sid)
    assert not db.audit.query(action="worker.record_usage", session_id=sid)
    assert db.get_session(sid).total_input_tokens == 0
    db._db.execute("DROP TRIGGER omit")
    assert charge(svc, sid) and not charge(svc, sid)
    assert db.get_session(sid).total_input_tokens == 5


@pytest.mark.parametrize("internal", [False, True])
@pytest.mark.parametrize("point", ["INSERT ON turns", "INSERT ON audit_log", "UPDATE OF updated_at ON sessions"])
def test_ignored_delivery_never_projects_or_blocks_retry(setup, point, internal):
    db, svc, sid, _, plan, post = setup
    run = launch(db, svc, plan)
    try:
        db._db.execute(f"CREATE TEMP TRIGGER omit BEFORE {point} BEGIN SELECT RAISE(IGNORE); END")
        if internal:
            run.finish()
            poll(run, lambda: run.snapshot().terminal)
            assert run.snapshot().can_retry
        else:
            with pytest.raises(PersistenceError):
                run.export()
        assert not db.load_turns(sid) and not svc.get_transcript()
        action = "worker.merge" if internal else "worker.export"
        assert not db.audit.query(action=action, session_id=sid)
        db._db.execute("DROP TRIGGER omit")
        if internal:
            run.retry_handoff()
            assert not run.snapshot().can_retry and run.snapshot().can_export
            with pytest.raises(ValueError):
                run.retry_handoff()
        else:
            assert run.export() and not run.export()
        assert len(db.load_turns(sid)) == len(svc.get_transcript()) == 1
        assert len(db.audit.query(action=action, session_id=sid)) == 1
        assert db.get_session(sid).total_input_tokens == 5 and post.call_count == 1
    finally:
        run.discard()
        poll(run, lambda: run.snapshot().terminal)


def test_lost_final_confirmation_rechecks_receipt_without_recharging(setup, monkeypatch):
    db, svc, sid, _, plan, post = setup
    run = launch(db, svc, plan)
    save = db.append_worker_handoff

    def lost(*args, **kwargs):
        assert save(*args, **kwargs)
        raise PersistenceError("lost confirmation")

    monkeypatch.setattr(db, "append_worker_handoff", lost)
    run.finish()
    poll(run, lambda: run.snapshot().terminal)
    assert run.snapshot().can_retry and len(db.load_turns(sid)) == 1 and not svc.get_transcript()
    monkeypatch.setattr(db, "append_worker_handoff", save)
    run.retry_handoff()
    assert len(db.load_turns(sid)) == len(svc.get_transcript()) == 1
    assert run.snapshot().can_export and post.call_count == 1
    assert db.get_session(sid).total_output_tokens == 3


@pytest.mark.parametrize("mutation", ["complete", "provider", "model_id", "turn_number", "source_sha256"])
def test_changed_source_invalidates_export_and_internal_batch(setup, mutation):
    db, svc, sid, _, plan, _ = setup
    run = launch(db, svc, plan)
    try:
        entry = db.audit.query(action="worker.record_usage", session_id=sid)[0]
        state = json.loads(entry["after_state"])
        state[mutation] = False if mutation == "complete" else "different"
        with db._db:
            db._db.execute("UPDATE audit_log SET after_state=? WHERE id=?", (json.dumps(state), entry["id"]))
        with pytest.raises(PersistenceError):
            run.export(selection=(0, 3))
        run.finish()
        poll(run, lambda: run.snapshot().terminal)
        assert not run.snapshot().can_export and not db.load_turns(sid)
    finally:
        run.discard()
        poll(run, lambda: run.snapshot().terminal)


@pytest.mark.parametrize("change", ["target", "lost_usage", "corrupt_usage", "corrupt_export", "live"])
def test_export_needs_matching_receipt_at_provider_boundary(setup, change):
    from services.provider_history import eligible_history
    db, svc, sid, _, plan, _ = setup
    run = launch(db, svc, plan)
    assert run.export(selection=(1, 5))
    run.discard()
    poll(run, lambda: run.snapshot().terminal)
    assert len(eligible_history(db.load_turns(sid))) == 1
    if change == "live":
        altered = replace(svc.get_transcript()[0], text="other text")
        assert not eligible_history((altered,))
        return
    with db._db:
        db._db.execute({
            "target": "UPDATE audit_log SET target_id='response-9' WHERE action='worker.export'",
            "lost_usage": "DELETE FROM audit_log WHERE action='worker.record_usage'",
            "corrupt_usage": "UPDATE audit_log SET after_state='{}' WHERE action='worker.record_usage'",
            "corrupt_export": "UPDATE turns SET text='Worker x · other'",
        }[change])
    stored = db.load_turns(sid)
    assert len(stored) == 1 and not eligible_history(stored)


def test_counter_reset_after_receipt_is_not_success(setup):
    db, svc, sid, *_ = setup
    db._db.execute("""CREATE TEMP TRIGGER reset AFTER INSERT ON audit_log
                    WHEN NEW.action='worker.record_usage' BEGIN
                    UPDATE sessions SET total_input_tokens=0 WHERE id=NEW.session_id; END""")
    with pytest.raises(PersistenceError):
        charge(svc, sid)
    assert not db.audit.query(action="worker.record_usage", session_id=sid)
    assert db.get_session(sid).total_output_tokens == 0


def test_unconfirmed_charge_stays_unresolved_until_recovery(setup):
    db, svc, sid, _, plan, post = setup
    db._db.execute("""CREATE TEMP TRIGGER omit BEFORE INSERT ON audit_log
                    WHEN NEW.action='worker.record_usage' BEGIN SELECT RAISE(IGNORE); END""")
    run = WorkerRun(plan, plan.build_worker(), svc, db)
    run.worker.start()
    poll(run, lambda: run.snapshot().terminal)
    assert not run.snapshot().can_export and not db.load_turns(sid)
    assert db.has_unpriced_worker_turns(sid)
    db._db.execute("DROP TRIGGER omit")
    with SqliteStore(db._path) as reopened:
        assert reopened.has_unpriced_worker_turns(sid)
        reopened.retry_worker_usage(sid)
        reopened.retry_worker_usage(sid)
        assert not reopened.has_unpriced_worker_turns(sid)
        assert len(reopened.audit.query(action="worker.record_usage", session_id=sid)) == 1
        assert reopened.get_session(sid).total_input_tokens == 5
        assert not reopened.load_turns(sid) and post.call_count == 1


@pytest.mark.parametrize("changed", ["model_id", "provider", "worker_sources", "turns_completed", "order"])
def test_direct_delivery_needs_exact_terminal_and_source_sequence(setup, changed):
    from core.worker_delivery import WorkerDelivery
    db, svc, sid, _, plan, post = setup
    run = launch(db, svc, plan)
    post.return_value.json.return_value["message"]["content"] = "second"
    run.resume("continue")
    poll(run, lambda: len(run.snapshot().responses) == 2 and run.snapshot().can_finish)
    run.finish()
    poll(run, lambda: run.snapshot().terminal)
    result = run.worker.get_result()
    sources = ("final answer", "second")
    proof = WorkerDelivery(plan.bind(run.worker), sources, result=result)
    key, text = proof.render()
    if changed == "order":
        proof = replace(proof, sources=sources[::-1])
    else:
        proof = replace(proof, result=replace(result, metrics={**result.metrics, changed: "other"}))
    with pytest.raises(PersistenceError):
        svc.handoff_worker_output(sid, run_id=result.session_id, handoff_id=key, text=text, internal=True,
                                  delivery=proof)
    assert len(db.load_turns(sid)) == 1 and post.call_count == 2
