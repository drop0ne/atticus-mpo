"""Native Auto must observe the durable outcome before another dispatch."""
import threading
import time
from dataclasses import replace

import pytest

from core.events import TURN_COMPLETED
from core.profiles import MissionProfile
from core.session import WorkerSession
from core.session_executor import SessionTurnResult
from core.types import Role, Speaker, Turn
from core.work_chunk import WorkChunk


class RecordingAdapter:
    def __init__(self, name, calls, respond):
        self.name = name
        self.dispatch_model_id = "resolved-" + name
        self.calls = calls
        self.respond = respond

    def execute_typed(self, *, history, objective, on_chunk, stop_event):
        self.calls.append((self.name, [(t.speaker, t.text) for t in history]))
        on_chunk("preview")
        return self.respond(SessionTurnResult(
            success=True, text=f"reply {len(self.calls)}", model_id=self.dispatch_model_id,
            provider=self.name, input_tokens=11, output_tokens=2,
        ))


def make_worker(calls, respond=lambda result: result, **overrides):
    profile = MissionProfile("run", "goal", "ollama", "model", "", "",
                             autonomous=True, max_auto_turns=3,
                             provider_rotation=("ollama", "openai", "gemini"))
    return WorkerSession(
        WorkChunk("c", "job", "title", "goal", ""), replace(profile, **overrides),
        typed_executor_factory=lambda name: RecordingAdapter(name, calls, respond),
        seed_turns=(Turn(Speaker.USER, Role.USER, "seed"),),
    )


def completion(worker):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        for event in worker.drain_events():
            if event.event_type == TURN_COMPLETED:
                return event.payload
        time.sleep(.002)
    pytest.fail("missing per-turn event")


def terminal(worker):
    worker._thread.join(timeout=3)
    result = worker.get_result()
    assert result is not None
    return result


def ack(worker, event, **outcome):
    return worker.acknowledge_turn(worker.session_id, event["turn_number"],
                                   event["provider"], **outcome)


def test_slow_single_consumer_owns_typed_progression():
    calls = []
    worker = make_worker(calls)
    worker.start()
    first = completion(worker)
    assert first["model_id"] == "resolved-ollama"
    assert not worker.acknowledge_turn("stale", 1, "ollama", saved=True)
    assert not worker.acknowledge_turn(worker.session_id, 1, "gemini", saved=True)
    assert not worker.acknowledge_turn(worker.session_id, 2, "ollama", saved=True)
    assert len(calls) == 1
    assert ack(worker, first, saved=True)
    assert not ack(worker, first, saved=True)
    for _ in range(2):
        assert ack(worker, completion(worker), saved=True)
    assert "turn limit" in terminal(worker).report.lower()
    assert calls == [
        ("ollama", [(Speaker.USER, "seed")]),
        ("openai", [(Speaker.USER, "seed"), (Speaker.OLLAMA, "reply 1")]),
        ("gemini", [(Speaker.USER, "seed"), (Speaker.OLLAMA, "reply 1"),
                    (Speaker.OPENAI, "reply 2")]),
    ]


@pytest.mark.parametrize(("saved", "reason"), [(False, "disk full"), (True, "spend limit")])
def test_durable_owner_stops_followup(saved, reason):
    calls = []
    worker = make_worker(calls)
    worker.start()
    assert ack(worker, completion(worker), saved=saved, stop_reason=reason)
    result = terminal(worker)
    assert reason in (result.report + str(result.errors))
    assert result.success == saved
    assert len(calls) == 1


@pytest.mark.parametrize(("text", "complete", "turns"), [
    ("It might say [[DONE]] someday", True, 3), ("done\n[[DONE]]", True, 1),
    ('"halt"', True, 3), ("halt", True, 1), ("cut off", False, 1),
])
def test_only_complete_standalone_markers_control_auto(text, complete, turns):
    calls = []
    worker = make_worker(calls, lambda r: replace(r, text=text, complete=complete),
                         stop_phrase="halt")
    worker.start()
    for _ in range(turns):
        assert ack(worker, completion(worker), saved=True)
    assert terminal(worker).transcript.count(text) == turns
    assert len(calls) == turns


def test_cancel_wakes_worker_during_unresolved_save():
    calls = []
    worker = make_worker(calls)
    worker.start()
    event = completion(worker)
    worker.cancel_and_discard()
    assert terminal(worker).discarded
    assert not ack(worker, event, saved=True)
    assert len(calls) == 1


def test_failure_after_preview_offers_one_incomplete_terminal():
    calls = []

    def fail(_result):
        raise OSError("connection lost")

    worker = make_worker(calls, fail)
    worker.start()
    event = completion(worker)
    assert event["text"] == "preview"
    assert event["input_tokens"] is None
    assert not event["complete"]
    assert ack(worker, event, saved=True)
    assert "connection lost" in str(terminal(worker).errors)
    assert len(calls) == 1


def test_cancel_in_flight_retains_authoritative_partial():
    calls = []
    started = threading.Event()
    release = threading.Event()

    def respond(result):
        started.set()
        assert release.wait(2)
        return replace(result, success=False, cancelled=True, complete=False, text="partial")

    worker = make_worker(calls, respond)
    worker.start()
    assert started.wait(2)
    worker.cancel_and_discard()
    release.set()
    assert completion(worker)["text"] == "partial"
    assert terminal(worker).discarded
    assert len(calls) == 1


def test_missing_ack_times_out_without_second_dispatch(monkeypatch):
    monkeypatch.setattr("core.session._SAVE_ACK_TIMEOUT", .03)
    calls = []
    worker = make_worker(calls)
    worker.start()
    event = completion(worker)
    assert "timed out" in str(terminal(worker).errors)
    assert not ack(worker, event, saved=True)
    assert len(calls) == 1


def test_returned_seed_snapshot_cannot_change_dispatch():
    calls = []
    worker = make_worker(calls, max_auto_turns=1)
    worker.seed_turns[0].text = "changed after construction"
    worker.start()
    assert ack(worker, completion(worker), saved=True)
    assert terminal(worker).success
    assert calls[0][1] == [(Speaker.USER, "seed")]


@pytest.mark.parametrize("limit", [0, -1, 51, True, 2.5])
def test_worker_rejects_unbounded_or_noninteger_profile(limit):
    with pytest.raises(ValueError, match="turn limit"):
        make_worker([], max_auto_turns=limit)

def test_empty_billed_result_still_requires_a_durable_usage_receipt(monkeypatch):
    def empty_result(self, **kwargs):
        self.calls.append(self.name)
        return SessionTurnResult(success=True, text="", model_id=self.dispatch_model_id,
                                 provider=self.name, input_tokens=42, output_tokens=5)

    monkeypatch.setattr(RecordingAdapter, "execute_typed", empty_result)
    calls = []
    worker = make_worker(calls)
    worker.start()
    event = completion(worker)
    assert (event["text"], event["input_tokens"], event["output_tokens"]) == ("", 42, 5)
    assert not event["complete"]
    assert ack(worker, event, saved=True)
    result = terminal(worker)
    assert not result.success
    assert result.transcript == ()
    assert len(calls) == 1


def test_unknown_output_usage_is_not_reported_as_zero():
    worker = make_worker([], lambda r: replace(
        r, output_tokens=0, metrics={"output_tokens_known": False},
    ), max_auto_turns=1)
    worker.start()
    assert ack(worker, completion(worker), saved=True)
    result = terminal(worker)
    assert "output usage unavailable" in result.report
    assert result.metrics["output_tokens"] is None
