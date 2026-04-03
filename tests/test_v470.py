"""Tests for v4.7.0 execution completion (D127).

Covers:
Part 1 — Multi-turn loop: single-turn exits, multi-turn pauses, [[DONE]] terminates
Part 2 — Deep stop propagation: stop_event passed to executor, cancelled result
Part 3 — Transcript merge: no duplication, canonical turns committed
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable

from core.profiles import MissionProfile
from core.session import _TERMINAL_STATES, SessionState, WorkerSession
from core.session_executor import SessionTurnResult
from core.work_chunk import WorkChunk

# ── Helpers ───────────────────────────────────────────────────────────────


def _make_chunk() -> WorkChunk:
    return WorkChunk(
        chunk_id="v470-chunk",
        parent_job_id="v470-job",
        title="v4.7.0 Test",
        objective="Test multi-turn",
        context="",
    )


def _make_profile(*, multi_turn: bool = False) -> MissionProfile:
    return MissionProfile(
        profile_id="v470-prof",
        goal="Test goal",
        provider="fake",
        model="fake-model",
        system_prompt="Test prompt",
        operator_seed_instructions="",
        multi_turn=multi_turn,
    )


def _wait_terminal(session: WorkerSession, timeout: float = 5.0) -> SessionState:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = session.state
        if state in _TERMINAL_STATES:
            return state
        time.sleep(0.02)
    return session.state


def _wait_state(session: WorkerSession, target: SessionState, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if session.state == target:
            return True
        time.sleep(0.02)
    return False


def _wait_call_count(executor: _CountingExecutor, target: int, timeout: float = 5.0) -> bool:
    """Wait until executor.call_count reaches target."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if executor.call_count >= target:
            return True
        time.sleep(0.02)
    return False


# ── Fake executors ────────────────────────────────────────────────────────


class _CountingExecutor:
    """Executor that counts calls and returns numbered responses."""

    def __init__(self) -> None:
        self.call_count = 0
        self.stop_events_received: list[threading.Event | None] = []

    def __call__(
        self,
        *,
        system_prompt: str,
        transcript_context: tuple[str, ...],
        objective: str,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult:
        self.call_count += 1
        self.stop_events_received.append(stop_event)
        text = f"Response #{self.call_count}"
        if on_chunk is not None:
            on_chunk(text)
        return SessionTurnResult(
            success=True,
            text=text,
            output_tokens=10,
            provider="fake",
            model_id="fake-model",
        )


class _SlowExecutor:
    """Executor that blocks until stop_event is set, for cancel testing."""

    def __call__(
        self,
        *,
        system_prompt: str,
        transcript_context: tuple[str, ...],
        objective: str,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult:
        if stop_event is not None:
            # Block until cancelled
            stop_event.wait(timeout=10.0)
            if stop_event.is_set():
                return SessionTurnResult(
                    success=False,
                    text="partial",
                    error="Cancelled mid-stream",
                    provider="fake",
                    model_id="fake-model",
                    cancelled=True,
                )
        time.sleep(5.0)
        return SessionTurnResult(
            success=True, text="done", output_tokens=1,
            provider="fake", model_id="fake-model",
        )


# ── Part 1: Multi-Turn Loop ──────────────────────────────────────────────


class TestSingleTurnTermination:
    """Single-turn profile exits after one cycle."""

    def test_single_turn_completes_after_one_call(self) -> None:
        executor = _CountingExecutor()
        session = WorkerSession(
            _make_chunk(), _make_profile(multi_turn=False), executor=executor,
        )
        session.start()
        state = _wait_terminal(session)

        assert state == SessionState.COMPLETED
        assert executor.call_count == 1
        result = session.get_result()
        assert result is not None
        assert result.success
        assert result.metrics.get("turns_completed") == 1


class TestMultiTurnLoop:
    """Multi-turn profile pauses between turns and supports [[DONE]]."""

    def test_multi_turn_pauses_after_first_turn(self) -> None:
        executor = _CountingExecutor()
        session = WorkerSession(
            _make_chunk(), _make_profile(multi_turn=True), executor=executor,
        )
        session.start()

        # Should pause after first turn
        assert _wait_state(session, SessionState.PAUSED_FOR_OPERATOR)
        assert executor.call_count == 1

    def test_multi_turn_resumes_on_instruction(self) -> None:
        executor = _CountingExecutor()
        session = WorkerSession(
            _make_chunk(), _make_profile(multi_turn=True), executor=executor,
        )
        session.start()
        assert _wait_state(session, SessionState.PAUSED_FOR_OPERATOR)

        # Send instruction → should execute another turn then pause again
        session.send_instruction("Continue elaborating")
        # Wait for the second turn to complete (not just state, which can race)
        assert _wait_call_count(executor, 2)
        assert _wait_state(session, SessionState.PAUSED_FOR_OPERATOR)
        assert executor.call_count == 2

    def test_multi_turn_done_command_completes(self) -> None:
        executor = _CountingExecutor()
        session = WorkerSession(
            _make_chunk(), _make_profile(multi_turn=True), executor=executor,
        )
        session.start()
        assert _wait_state(session, SessionState.PAUSED_FOR_OPERATOR)

        session.send_instruction("[[DONE]]")
        state = _wait_terminal(session)

        assert state == SessionState.COMPLETED
        assert executor.call_count == 1
        result = session.get_result()
        assert result is not None
        assert result.success

    def test_multi_turn_transcript_accumulates(self) -> None:
        executor = _CountingExecutor()
        session = WorkerSession(
            _make_chunk(), _make_profile(multi_turn=True), executor=executor,
        )
        session.start()
        assert _wait_state(session, SessionState.PAUSED_FOR_OPERATOR)

        session.send_instruction("More detail please")
        # Wait for second turn to complete before sending [[DONE]]
        assert _wait_call_count(executor, 2)
        assert _wait_state(session, SessionState.PAUSED_FOR_OPERATOR)

        session.send_instruction("[[DONE]]")
        _wait_terminal(session)

        result = session.get_result()
        assert result is not None
        # Transcript should have turn 1 response, operator instruction,
        # turn 2 response, [[DONE]], and completion report
        assert len(result.transcript) >= 4
        assert "Response #1" in result.transcript
        assert "Response #2" in result.transcript

    def test_multi_turn_cancel_during_pause(self) -> None:
        executor = _CountingExecutor()
        session = WorkerSession(
            _make_chunk(), _make_profile(multi_turn=True), executor=executor,
        )
        session.start()
        assert _wait_state(session, SessionState.PAUSED_FOR_OPERATOR)

        session.cancel_and_discard()
        state = _wait_terminal(session)

        assert state == SessionState.DISCARDED
        assert executor.call_count == 1


# ── Part 2: Deep Stop Propagation ────────────────────────────────────────


class TestStopPropagation:
    """Verify stop_event is passed through to the executor."""

    def test_stop_event_passed_to_executor(self) -> None:
        executor = _CountingExecutor()
        session = WorkerSession(
            _make_chunk(), _make_profile(multi_turn=False), executor=executor,
        )
        session.start()
        _wait_terminal(session)

        # The executor should have received the session's _cancel event
        assert len(executor.stop_events_received) == 1
        assert executor.stop_events_received[0] is session._cancel

    def test_cancel_during_active_stream(self) -> None:
        """Setting cancel mid-stream should terminate promptly."""
        executor = _SlowExecutor()
        session = WorkerSession(
            _make_chunk(), _make_profile(multi_turn=False), executor=executor,
        )
        session.start()
        time.sleep(0.1)

        session.cancel_and_discard()
        state = _wait_terminal(session, timeout=3.0)

        assert state == SessionState.DISCARDED
        result = session.get_result()
        assert result is not None
        assert result.discarded

    def test_cancelled_result_does_not_crash(self) -> None:
        """A cancelled SessionTurnResult should be handled cleanly."""
        executor = _SlowExecutor()
        session = WorkerSession(
            _make_chunk(), _make_profile(multi_turn=False), executor=executor,
        )
        session.start()
        time.sleep(0.1)

        session.cancel_and_discard()
        state = _wait_terminal(session, timeout=3.0)

        # Should reach terminal state without exception
        assert state in _TERMINAL_STATES


# ── Part 2 extras: SessionTurnResult.cancelled field ──────────────────────


class TestSessionTurnResultCancelled:

    def test_cancelled_field_defaults_false(self) -> None:
        result = SessionTurnResult(success=True)
        assert result.cancelled is False

    def test_cancelled_field_explicit(self) -> None:
        result = SessionTurnResult(success=False, cancelled=True)
        assert result.cancelled is True


# ── Part 3: Transcript Merge (structural) ─────────────────────────────────


class TestTranscriptMerge:

    def test_completed_result_has_canonical_transcript(self) -> None:
        """Multi-turn completed result should contain all provider responses."""
        executor = _CountingExecutor()
        session = WorkerSession(
            _make_chunk(), _make_profile(multi_turn=True), executor=executor,
        )
        session.start()
        assert _wait_state(session, SessionState.PAUSED_FOR_OPERATOR)
        session.send_instruction("[[DONE]]")
        _wait_terminal(session)

        result = session.get_result()
        assert result is not None
        # Only canonical lines (not meta) should be committal
        canonical = [
            line for line in result.transcript
            if not line.startswith("[operator")
            and not line.startswith("[error")
            and not line.startswith("Completed ")
            and line.strip()
        ]
        assert len(canonical) >= 1  # at least the provider response

    def test_discarded_result_not_merged(self) -> None:
        """Discarded sessions should not produce a success=True result."""
        executor = _CountingExecutor()
        session = WorkerSession(
            _make_chunk(), _make_profile(multi_turn=True), executor=executor,
        )
        session.start()
        assert _wait_state(session, SessionState.PAUSED_FOR_OPERATOR)
        session.cancel_and_discard()
        _wait_terminal(session)

        result = session.get_result()
        assert result is not None
        assert not result.success
        assert result.discarded
