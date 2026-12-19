"""Stream counters are independent snapshots, including on cooperative cancellation."""
import json
import threading
import time
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from core.types import ProgramSettings, ProviderName, SecretStr
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.worker_plan import plan_worker
from services.worker_run import WorkerRun


def frame(provider, counts, first):
    if counts is None:
        return NS(choices=[], candidates=[], text="")
    inputs, outputs = counts
    if provider == ProviderName.OPENAI:
        choice = NS(finish_reason="stop", delta=NS(content="ok"))
        return NS(choices=[choice] if first else [], usage=NS(prompt_tokens=inputs, completion_tokens=outputs))
    return NS(text="ok" if first else "", candidates=[NS(finish_reason="STOP")] if first else [],
              usage_metadata=NS(prompt_token_count=inputs, candidates_token_count=outputs))


@pytest.mark.parametrize("provider", [ProviderName.OPENAI, ProviderName.GEMINI])
@pytest.mark.parametrize(("initial", "trailer", "expected", "cancel"), [
    *[((5, None), (bad, 3), (5, 3), False) for bad in (2**63, -1, True, "5")],
    *[((None, 3), (5, bad), (5, 3), False) for bad in (2**63, -1, True, "3")],
    ((5, None), (True, 3), (5, 3), True),
    ((None, 3), (5, -1), (5, 3), True),
    ((None, None), (-1, 3), (None, 3), False),
    ((None, None), (5, "3"), (5, None), False),
    ((5, 3), (0, 0), (0, 0), False),
    ((0, 0), (-1, True), (0, 0), False),
    ((5, 3), (7, 4), (7, 4), False),
    ((5, 3), (None, None), (5, 3), False),
    ((5, 3), None, (5, 3), False),
])
def test_cloud_worker_accounts_last_reliable_counts(tmp_path, provider, initial, trailer, expected, cancel):
    key = SecretStr("fixture")
    cfg = ProgramSettings(enabled_providers=(provider.value,), starter_provider=provider, stream=True,
                          max_bridge_turns=1, openai_key=key, gemini_key=key, openai_model="gpt-4o",
                          gemini_model="gemini-2.5-flash")
    entered = threading.Event()
    release = threading.Event()

    def chunks():
        yield frame(provider, initial, True)
        if cancel:
            entered.set()
            assert release.wait(5)
        yield frame(provider, trailer, False)

    path = tmp_path / "usage.db"
    with (SqliteStore(path) as db, patch("providers.openai_provider.OpenAI") as openai,
          patch("providers.gemini_provider.genai.Client") as google):
        call = (openai.return_value.chat.completions.create if provider == ProviderName.OPENAI else
                google.return_value.models.generate_content_stream)
        call.return_value = chunks()
        service = ConversationService(db)
        sid = service.new_session("fixture")
        plan = plan_worker(cfg, db.get_session(sid), (), "fixture")
        run = WorkerRun(plan, plan.build_worker(), service, db)
        run.worker.start()
        if cancel:
            try:
                assert entered.wait(5)
                run.discard()
            finally:
                release.set()
        deadline = time.monotonic() + 5
        while not run.snapshot().terminal and time.monotonic() < deadline:
            run.poll()
            time.sleep(.002)
        assert run.snapshot().terminal and call.call_count == 1
        service.close()

    with SqliteStore(path) as db:
        rows = db.audit.query(action="worker.record_usage", session_id=sid)
        assert len(rows) == 1
        state = json.loads(rows[0]["after_state"])
        assert (state["input_tokens"], state["output_tokens"]) == expected
        assert state["complete"] is not cancel
        if cancel:
            assert state["source_sha256"] is None and not db.load_turns(sid)
        assert db.has_unpriced_worker_turns(sid) is (None in expected)
        totals = db.get_session(sid)
        assert (totals.total_input_tokens, totals.total_output_tokens) == tuple(n or 0 for n in expected)
        if None in expected:
            assert state["cost_usd"] is None
        elif expected == (0, 0):
            assert state["cost_usd"] == 0.0
        else:
            assert state["cost_usd"] == totals.total_cost_usd > 0.0
