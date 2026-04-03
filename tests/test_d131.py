"""Tests for D131 — Bridge Auto Migration (LoopEngine → WorkerSession).

Covers:
Part 1 — Autonomous loop with deterministic provider rotation
Part 2 — LoopEngine deprecation guard
Part 3 — MAX_AUTO_TURNS safety cap, [[DONE]] exit, cancel exit
Part 4 — State/lifecycle (pause at safe boundary)
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable

import pytest

from core.profiles import MissionProfile
from core.session import _TERMINAL_STATES, SessionState, WorkerSession
from core.session_executor import SessionTurnResult
from core.work_chunk import WorkChunk

# ── Helpers ───────────────────────────────────────────────────────────────


def _make_chunk() -> WorkChunk:
    return WorkChunk(
        chunk_id="d131-chunk",
        parent_job_id="d131-job",
        title="D131 Test",
        objective="Test bridge auto",
        context="",
    )


def _make_auto_profile(
    *,
    rotation: tuple[str, ...] = ("prov_a", "prov_b", "prov_c"),
    max_turns: int = 25,
) -> MissionProfile:
    return MissionProfile(
        profile_id="d131-prof",
        goal="Test autonomous rotation",
        provider=rotation[0],
        model="test-model",
        system_prompt="Test prompt",
        operator_seed_instructions="",
        autonomous=True,
        max_auto_turns=max_turns,
        provider_rotation=rotation,
    )


def _wait_terminal(session: WorkerSession, timeout: float = 10.0) -> SessionState:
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


# ── Fake executors ────────────────────────────────────────────────────────


class _RotationTracker:
    """Executor factory that tracks which providers were called."""

    def __init__(self, done_at_turn: int | None = None) -> None:
        self.calls: list[str] = []
        self._done_at_turn = done_at_turn

    def make_executor(self, provider_name: str) -> _TrackedExecutor:
        return _TrackedExecutor(self, provider_name, self._done_at_turn)


class _TrackedExecutor:
    """Executor that records its calls and optionally emits [[DONE]]."""

    def __init__(self, tracker: _RotationTracker, provider: str, done_at: int | None) -> None:
        self._tracker = tracker
        self._provider = provider
        self._done_at = done_at

    def __call__(
        self,
        *,
        system_prompt: str,
        transcript_context: tuple[str, ...],
        objective: str,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult:
        turn_num = len(self._tracker.calls)
        self._tracker.calls.append(self._provider)

        text = f"Response from {self._provider} (turn {turn_num})"
        if self._done_at is not None and turn_num >= self._done_at:
            text += " [[DONE]]"

        if on_chunk is not None:
            on_chunk(text)

        return SessionTurnResult(
            success=True,
            text=text,
            output_tokens=10,
            provider=self._provider,
            model_id="test-model",
        )


class _SlowCancellableExecutor:
    """Executor that blocks until stop_event is set."""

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
            stop_event.wait(timeout=10.0)
            if stop_event.is_set():
                return SessionTurnResult(
                    success=False, text="partial", error="Cancelled",
                    provider="slow", model_id="test", cancelled=True,
                )
        return SessionTurnResult(
            success=True, text="done", output_tokens=1,
            provider="slow", model_id="test",
        )


# ── Part 1: Deterministic rotation ───────────────────────────────────────


class TestDeterministicRotation:

    def test_rotation_follows_sequence(self) -> None:
        """Providers should be called in strict rotation order."""
        tracker = _RotationTracker(done_at_turn=5)
        session = WorkerSession(
            _make_chunk(),
            _make_auto_profile(rotation=("A", "B", "C"), max_turns=6),
            executor_factory=tracker.make_executor,
        )
        session.start()
        _wait_terminal(session)

        # Should have called 6 providers: A B C A B C (but [[DONE]] at turn 5)
        assert len(tracker.calls) >= 5
        for i, call in enumerate(tracker.calls):
            expected = ("A", "B", "C")[i % 3]
            assert call == expected, f"Turn {i}: expected {expected}, got {call}"

    def test_autonomous_completes_successfully(self) -> None:
        tracker = _RotationTracker(done_at_turn=2)
        session = WorkerSession(
            _make_chunk(),
            _make_auto_profile(rotation=("X", "Y"), max_turns=10),
            executor_factory=tracker.make_executor,
        )
        session.start()
        state = _wait_terminal(session)

        assert state == SessionState.COMPLETED
        result = session.get_result()
        assert result is not None
        assert result.success

    def test_transcript_accumulates_across_providers(self) -> None:
        tracker = _RotationTracker(done_at_turn=3)
        session = WorkerSession(
            _make_chunk(),
            _make_auto_profile(rotation=("P1", "P2"), max_turns=10),
            executor_factory=tracker.make_executor,
        )
        session.start()
        _wait_terminal(session)

        result = session.get_result()
        assert result is not None
        assert len(result.transcript) >= 3


# ── Part 2: LoopEngine deprecation ───────────────────────────────────────


class TestLoopEngineDeprecation:

    def test_loop_engine_start_raises_runtime_error(self) -> None:
        """LoopEngine.start() must raise RuntimeError."""
        from core.execution_plan import RoutingMode, make_plan
        from services.loop_engine import LoopEngine

        plan = make_plan(
            routing_mode=RoutingMode.ROUND_ROBIN,
            participant_order=("openai",),
            max_turns=1,
        )
        engine = LoopEngine(plan, lambda r: True)

        with pytest.raises(RuntimeError, match="deprecated"):
            engine.start()


# ── Part 3: Safety exits ─────────────────────────────────────────────────


class TestSafetyExits:

    def test_done_in_output_terminates(self) -> None:
        """[[DONE]] in provider output should halt the loop."""
        tracker = _RotationTracker(done_at_turn=2)
        session = WorkerSession(
            _make_chunk(),
            _make_auto_profile(max_turns=25),
            executor_factory=tracker.make_executor,
        )
        session.start()
        state = _wait_terminal(session)

        assert state == SessionState.COMPLETED
        # Should not have run all 25 turns
        assert len(tracker.calls) <= 4

    def test_max_auto_turns_terminates(self) -> None:
        """MAX_AUTO_TURNS should halt the loop even without [[DONE]]."""
        tracker = _RotationTracker(done_at_turn=None)  # never emits [[DONE]]
        session = WorkerSession(
            _make_chunk(),
            _make_auto_profile(max_turns=5),
            executor_factory=tracker.make_executor,
        )
        session.start()
        state = _wait_terminal(session)

        assert state == SessionState.COMPLETED
        assert len(tracker.calls) == 5

        result = session.get_result()
        assert result is not None
        assert "[safety] MAX_AUTO_TURNS (5) reached" in "\n".join(result.transcript)

    def test_cancel_terminates_autonomous_loop(self) -> None:
        """Cancel should halt the loop promptly."""
        def slow_factory(name: str) -> _SlowCancellableExecutor:
            return _SlowCancellableExecutor()

        session = WorkerSession(
            _make_chunk(),
            _make_auto_profile(max_turns=25),
            executor_factory=slow_factory,
        )
        session.start()
        time.sleep(0.1)

        session.cancel_and_discard()
        state = _wait_terminal(session, timeout=5.0)

        assert state == SessionState.DISCARDED
        result = session.get_result()
        assert result is not None
        assert result.discarded


# ── Part 4: Pause at safe boundary ───────────────────────────────────────


class TestPauseAtBoundary:

    def test_interrupt_pauses_autonomous_loop(self) -> None:
        """Request Pause should halt autonomous loop at next boundary."""

        class _SlowTracker:
            """Executor factory with a per-turn delay for interrupt testing."""

            def __init__(self) -> None:
                self.calls: list[str] = []

            def make_executor(self, provider_name: str) -> Callable[..., SessionTurnResult]:
                tracker = self

                def _exec(
                    *,
                    system_prompt: str,
                    transcript_context: tuple[str, ...],
                    objective: str,
                    on_chunk: Callable[[str], None] | None = None,
                    stop_event: threading.Event | None = None,
                ) -> SessionTurnResult:
                    tracker.calls.append(provider_name)
                    time.sleep(0.05)  # slow enough for interrupt to be caught
                    return SessionTurnResult(
                        success=True,
                        text=f"Response from {provider_name}",
                        output_tokens=10,
                        provider=provider_name,
                        model_id="test",
                    )

                return _exec

        tracker = _SlowTracker()
        session = WorkerSession(
            _make_chunk(),
            _make_auto_profile(max_turns=25),
            executor_factory=tracker.make_executor,
        )
        session.start()
        time.sleep(0.15)  # let a few turns complete

        session.request_interrupt()
        assert _wait_state(session, SessionState.PAUSED_FOR_OPERATOR, timeout=5.0)

        # Should have run at least 1 turn before pausing
        assert len(tracker.calls) >= 1

        # Resume with [[DONE]] to complete
        session.send_instruction("[[DONE]]")
        state = _wait_terminal(session)
        assert state == SessionState.COMPLETED
