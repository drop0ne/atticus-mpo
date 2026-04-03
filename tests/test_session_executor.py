"""Tests for Phase 3 Worker Session executor seam (D125).

Covers:
1. SessionTurnExecutor protocol conformance
2. WorkerSession with real (fake) executor — success path
3. WorkerSession with failing executor — error path
4. WorkerSession with executor + cancel — cancel path
5. Stub path preserved — executor=None still runs Phase 1 stub
6. ProviderTurnAdapter construction (unit, no live API)
7. SessionTurnResult immutability
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable

import pytest

from core.events import (
    COMPLETED,
    ERROR_RAISED,
    OUTPUT_CHUNK,
)
from core.profiles import MissionProfile
from core.session import _TERMINAL_STATES, SessionState, WorkerSession
from core.session_executor import SessionTurnExecutor, SessionTurnResult
from core.work_chunk import WorkChunk

# ── Helpers ───────────────────────────────────────────────────────────────


def _make_chunk() -> WorkChunk:
    return WorkChunk(
        chunk_id="test-chunk-exec",
        parent_job_id="test-job-exec",
        title="Executor Test Task",
        objective="Verify executor path",
        context="Unit test context",
    )


def _make_profile() -> MissionProfile:
    return MissionProfile(
        profile_id="test-profile-exec",
        goal="Test executor goal",
        provider="fake",
        model="fake-model",
        system_prompt="You are a test assistant.",
        operator_seed_instructions="",
    )


def _wait_terminal(session: WorkerSession, timeout: float = 5.0) -> SessionState:
    """Block until session reaches a terminal state or timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if session.state in _TERMINAL_STATES:
            return session.state
        time.sleep(0.02)
    return session.state


# ── Fake executors ────────────────────────────────────────────────────────


class FakeSuccessExecutor:
    """Executor that returns a successful result with chunked streaming."""

    def __init__(self, response_text: str = "Hello from fake provider") -> None:
        self._response_text = response_text
        self.call_count = 0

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
        # Simulate streaming chunks
        if on_chunk is not None:
            words = self._response_text.split()
            for word in words:
                on_chunk(word + " ")
        return SessionTurnResult(
            success=True,
            text=self._response_text,
            output_tokens=len(self._response_text.split()),
            input_tokens=42,
            provider="fake",
            model_id="fake-model",
        )


class FakeFailingExecutor:
    """Executor that returns a failure result."""

    def __call__(
        self,
        *,
        system_prompt: str,
        transcript_context: tuple[str, ...],
        objective: str,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult:
        return SessionTurnResult(
            success=False,
            error="Simulated provider failure",
            provider="fake",
            model_id="fake-model",
        )


class FakeRaisingExecutor:
    """Executor that raises an exception."""

    def __call__(
        self,
        *,
        system_prompt: str,
        transcript_context: tuple[str, ...],
        objective: str,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult:
        msg = "Unexpected crash"
        raise RuntimeError(msg)


class FakeSlowExecutor:
    """Executor that blocks for a while — used for cancel tests."""

    def __call__(
        self,
        *,
        system_prompt: str,
        transcript_context: tuple[str, ...],
        objective: str,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult:
        time.sleep(2.0)
        return SessionTurnResult(
            success=True,
            text="Should not see this",
            output_tokens=0,
            provider="fake",
            model_id="fake-model",
        )


# ── Protocol conformance ─────────────────────────────────────────────────


class TestSessionTurnExecutorProtocol:
    """Verify fake executors conform to the protocol."""

    def test_success_executor_is_protocol_compliant(self) -> None:
        executor = FakeSuccessExecutor()
        assert isinstance(executor, SessionTurnExecutor)

    def test_failing_executor_is_protocol_compliant(self) -> None:
        executor = FakeFailingExecutor()
        assert isinstance(executor, SessionTurnExecutor)


# ── SessionTurnResult ─────────────────────────────────────────────────────


class TestSessionTurnResult:

    def test_result_is_frozen(self) -> None:
        result = SessionTurnResult(success=True, text="hello")
        with pytest.raises(AttributeError):
            result.text = "mutated"  # type: ignore[misc]

    def test_result_defaults(self) -> None:
        result = SessionTurnResult(success=False)
        assert result.text == ""
        assert result.output_tokens == 0
        assert result.input_tokens is None
        assert result.error == ""
        assert result.provider == ""


# ── WorkerSession with executor — success ─────────────────────────────────


class TestWorkerSessionRealExecutor:

    def test_success_path_completes(self) -> None:
        executor = FakeSuccessExecutor("Test response from provider")
        session = WorkerSession(_make_chunk(), _make_profile(), executor=executor)
        session.start()
        final_state = _wait_terminal(session)

        assert final_state == SessionState.COMPLETED
        assert executor.call_count == 1

        result = session.get_result()
        assert result is not None
        assert result.success is True
        assert "output_tokens" in result.metrics
        assert result.metrics["provider"] == "fake"

    def test_success_emits_output_chunks(self) -> None:
        executor = FakeSuccessExecutor("Word1 Word2 Word3")
        session = WorkerSession(_make_chunk(), _make_profile(), executor=executor)
        session.start()
        _wait_terminal(session)

        events = session.drain_events()
        output_events = [e for e in events if e.event_type == OUTPUT_CHUNK]
        assert len(output_events) >= 1  # at least the final text event

    def test_success_emits_completed_event(self) -> None:
        executor = FakeSuccessExecutor()
        session = WorkerSession(_make_chunk(), _make_profile(), executor=executor)
        session.start()
        _wait_terminal(session)

        events = session.drain_events()
        completed_events = [e for e in events if e.event_type == COMPLETED]
        assert len(completed_events) == 1

    def test_success_mission_result_has_transcript(self) -> None:
        executor = FakeSuccessExecutor("Some provider output")
        session = WorkerSession(_make_chunk(), _make_profile(), executor=executor)
        session.start()
        _wait_terminal(session)

        result = session.get_result()
        assert result is not None
        assert len(result.transcript) >= 1


# ── WorkerSession with executor — failure ─────────────────────────────────


class TestWorkerSessionExecutorFailure:

    def test_failing_executor_produces_failed_state(self) -> None:
        executor = FakeFailingExecutor()
        session = WorkerSession(_make_chunk(), _make_profile(), executor=executor)
        session.start()
        final_state = _wait_terminal(session)

        assert final_state == SessionState.FAILED

        result = session.get_result()
        assert result is not None
        assert result.success is False
        assert "Simulated provider failure" in result.errors[0]

    def test_raising_executor_produces_failed_state(self) -> None:
        executor = FakeRaisingExecutor()
        session = WorkerSession(_make_chunk(), _make_profile(), executor=executor)
        session.start()
        final_state = _wait_terminal(session)

        assert final_state == SessionState.FAILED

        result = session.get_result()
        assert result is not None
        assert result.success is False

    def test_failure_emits_error_event(self) -> None:
        executor = FakeFailingExecutor()
        session = WorkerSession(_make_chunk(), _make_profile(), executor=executor)
        session.start()
        _wait_terminal(session)

        events = session.drain_events()
        error_events = [e for e in events if e.event_type == ERROR_RAISED]
        assert len(error_events) == 1


# ── WorkerSession with executor — cancel ──────────────────────────────────


class TestWorkerSessionExecutorCancel:

    def test_cancel_before_start(self) -> None:
        """Cancel set before start still reaches DISCARDED via _run_real pre-flight."""
        executor = FakeSuccessExecutor()
        session = WorkerSession(_make_chunk(), _make_profile(), executor=executor)
        session.cancel_and_discard()
        session.start()
        final_state = _wait_terminal(session)

        assert final_state == SessionState.DISCARDED
        assert executor.call_count == 0

        result = session.get_result()
        assert result is not None
        assert result.discarded is True


# ── Stub path preserved ──────────────────────────────────────────────────


class TestStubPathPreserved:

    def test_no_executor_runs_stub(self) -> None:
        """executor=None should produce the exact same Phase 1 stub behavior."""
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        final_state = _wait_terminal(session)

        assert final_state == SessionState.COMPLETED

        result = session.get_result()
        assert result is not None
        assert result.success is True
        assert result.metrics.get("steps_completed") == 5

    def test_no_executor_emits_stub_chunks(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        _wait_terminal(session)

        events = session.drain_events()
        output_events = [e for e in events if e.event_type == OUTPUT_CHUNK]
        assert len(output_events) == 5  # _STUB_STEPS


# ── ProviderTurnAdapter construction ──────────────────────────────────────


class TestProviderTurnAdapterConstruction:
    """Test adapter construction without live API calls."""

    def test_adapter_satisfies_protocol(self) -> None:
        from core.types import ProviderConfig, ProviderName, SecretStr
        from services.session_turn_adapter import ProviderTurnAdapter

        adapter = ProviderTurnAdapter(
            provider_name=ProviderName.OPENAI,
            api_key=SecretStr("test-key"),
            model_id="gpt-5.4",
            provider_config=ProviderConfig(temperature=0.2),
            max_output_tokens=1200,
            context_turns=20,
            stream=True,
        )
        assert isinstance(adapter, SessionTurnExecutor)
