"""Detached workers advance only on an operator decision after accounting."""
import threading
import time
from dataclasses import replace

import pytest

from core.events import TURN_COMPLETED
from core.profiles import MissionProfile
from core.session import SessionState, WorkerSession
from core.session_executor import SessionTurnResult
from core.types import Role, Speaker, Turn
from core.work_chunk import WorkChunk


class Adapter:
    dispatch_model_id = "resolved-worker"

    def __init__(self, *, complete=True):
        self.calls = []
        self.entered = threading.Event()
        self.release = threading.Event()
        self.complete = complete

    def execute_typed(self, *, history, objective, on_chunk, stop_event):
        self.calls.append((objective, [(turn.speaker, turn.text) for turn in history]))
        on_chunk("preview")
        self.entered.set()
        assert self.release.wait(2)
        return SessionTurnResult(
            success=True, provider="ollama", model_id=self.dispatch_model_id,
            text="[[DONE]]", output_tokens=7, input_tokens=11, complete=self.complete,
            cancelled=stop_event.is_set(),
        )


def worker_for(adapter, **fields):
    profile = MissionProfile("profile", "worker goal", "ollama", "resolved-worker", "prompt",
                             "initial instruction", multi_turn=True, max_auto_turns=4)
    return WorkerSession(WorkChunk("chunk", "parent", "title", "worker goal", ""),
                         replace(profile, **fields), interactive_executor=adapter,
                         seed_turns=(Turn(Speaker.GEMINI, Role.ASSISTANT, "parent context"),))


def wait_for(condition):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(.002)
    pytest.fail("Timed out waiting for the worker")


def completion(worker):
    return wait_for(lambda: next((e.payload for e in worker.drain_events()
                                 if e.event_type == TURN_COMPLETED), None))


def confirm(worker, payload, *, saved=True, reason=""):
    return worker.acknowledge_worker_turn(worker.session_id, payload["turn_number"],
                                          payload["provider"], usage_saved=saved, stop_reason=reason)


def test_pause_instruction_and_finish_at_acknowledged_boundary():
    adapter = Adapter()
    worker = worker_for(adapter)
    worker.start()
    assert adapter.entered.wait(2)
    worker.request_interrupt()
    assert worker.state == SessionState.INTERRUPT_REQUESTED
    with pytest.raises(ValueError):
        worker.send_instruction("too early")
    adapter.release.set()
    one = completion(worker)
    assert one["text"] == "[[DONE]]" and one["model_id"] == adapter.dispatch_model_id
    assert not worker.acknowledge_turn(worker.session_id, 1, "ollama", saved=True)
    assert not worker.acknowledge_worker_turn("stale", 1, "ollama", usage_saved=True)
    with pytest.raises(ValueError):
        worker.finish()
    assert confirm(worker, one)
    assert not confirm(worker, one)
    wait_for(lambda: worker.state == SessionState.PAUSED_FOR_OPERATOR)
    with pytest.raises(ValueError):
        worker.send_instruction(" ")
    worker.send_instruction("second instruction")
    with pytest.raises(ValueError):
        worker.send_instruction("duplicate")
    two = completion(worker)
    assert confirm(worker, two)
    wait_for(lambda: worker.state == SessionState.PAUSED_FOR_OPERATOR)
    worker.finish()
    with pytest.raises(ValueError):
        worker.finish()
    result = wait_for(worker.get_result)
    first = [(Speaker.GEMINI, "parent context"), (Speaker.USER, "initial instruction")]
    second = [*first, (Speaker.OLLAMA, "[[DONE]]"), (Speaker.USER, "second instruction")]
    assert adapter.calls == [("worker goal", first), ("worker goal", second)]
    assert result.success and result.metrics["turns_completed"] == 2
    assert result.metrics["input_tokens"] == 22 and result.metrics["output_tokens"] == 14


@pytest.mark.parametrize("when", ["stream", "await_ack", "paused"])
def test_discard_reconciles_billed_usage_without_dispatching_again(when):
    adapter = Adapter()
    worker = worker_for(adapter)
    worker.start()
    assert adapter.entered.wait(2)
    if when == "stream":
        worker.cancel_and_discard()
    adapter.release.set()
    event = completion(worker)
    assert event["input_tokens"] == 11 and event["output_tokens"] == 7
    if when == "await_ack":
        worker.cancel_and_discard()
    assert confirm(worker, event)
    if when == "paused":
        wait_for(lambda: worker.state == SessionState.PAUSED_FOR_OPERATOR)
        worker.cancel_and_discard()
    result = wait_for(worker.get_result)
    assert result.discarded and not result.success and len(adapter.calls) == 1


@pytest.mark.parametrize(("complete", "saved", "reason", "success"), [
    (True, True, "", True),
    (True, True, "Spend limit reached", True),
    (False, True, "", False),
    (True, False, "disk full", False),
])
def test_cap_budget_incomplete_and_failed_receipt(complete, saved, reason, success):
    adapter = Adapter(complete=complete)
    adapter.release.set()
    worker = worker_for(adapter, max_auto_turns=1 if not reason else 4)
    worker.start()
    event = completion(worker)
    assert event["complete"] == complete
    assert confirm(worker, event, saved=saved, reason=reason)
    result = wait_for(worker.get_result)
    assert result.success == success and len(adapter.calls) == 1
    if reason:
        assert reason in (result.report + str(result.errors))


@pytest.mark.parametrize("fields", [{"max_auto_turns": 0}, {"max_auto_turns": 51},
                                    {"autonomous": True}, {"multi_turn": False},
                                    {"provider_rotation": ("ollama",)}])
def test_invalid_worker_modes_are_rejected(fields):
    with pytest.raises(ValueError):
        worker_for(Adapter(), **fields)
