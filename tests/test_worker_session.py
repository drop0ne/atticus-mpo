"""Tests for Phase 1 Worker Session architecture (D122).

Covers all 10 acceptance conditions from the Phase 1 work instruction:
1. Headless instantiation from WorkChunk + MissionProfile
2. start() launches a background daemon thread
3. Session emits ordered SessionEvents into its queue
4. drain_events() returns events cleanly without UI dependencies
5. request_interrupt() causes cooperative pause at safe boundary
6. send_instruction() resumes a paused session
7. cancel_and_discard() terminates into discarded terminal result
8. Completed/discarded/failed runs produce immutable MissionResult
9. Code compiles under Python 3.11
10. No UI imports or widget access in core session code
"""
from __future__ import annotations

import importlib
import time
from pathlib import Path

import pytest

from core.events import (
    COMPLETED,
    INSTRUCTION_RECEIVED,
    OUTPUT_CHUNK,
    SESSION_STARTED,
    STATUS_CHANGED,
    SessionEvent,
)
from core.profiles import MissionProfile
from core.results import MissionResult
from core.session import _TERMINAL_STATES, SessionState, WorkerSession
from core.work_chunk import WorkChunk

# ── Helpers ───────────────────────────────────────────────────────────────

def _make_chunk() -> WorkChunk:
    return WorkChunk(
        chunk_id="test-chunk-001",
        parent_job_id="test-job-001",
        title="Test Task",
        objective="Verify stub loop",
        context="Unit test context",
        acceptance_criteria=("runs to completion",),
    )


def _make_profile() -> MissionProfile:
    return MissionProfile(
        profile_id="test-profile-001",
        goal="Test goal",
        provider="stub",
        model="stub-model",
        system_prompt="You are a test.",
        operator_seed_instructions="Run the test.",
    )


def _wait_for_state(
    session: WorkerSession, target: SessionState, timeout: float = 5.0,
) -> bool:
    """Poll until session reaches the target state or timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if session.state == target:
            return True
        time.sleep(0.01)
    return False


def _wait_for_terminal(session: WorkerSession, timeout: float = 5.0) -> bool:
    """Poll until session reaches any terminal state."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if session.state in _TERMINAL_STATES:
            return True
        time.sleep(0.01)
    return False


def _collect_all_events(session: WorkerSession, timeout: float = 5.0) -> list[SessionEvent]:
    """Wait for terminal and collect all events."""
    _wait_for_terminal(session, timeout)
    time.sleep(0.05)  # let final events propagate
    return session.drain_events()


# ── AC1: Headless instantiation ───────────────────────────────────────────

class TestInstantiation:
    def test_creates_from_chunk_and_profile(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        assert session.state == SessionState.CREATED
        assert session.session_id  # non-empty
        assert session.get_result() is None


# ── AC2: start() launches daemon thread ───────────────────────────────────

class TestStart:
    def test_start_transitions_and_launches_thread(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        assert _wait_for_terminal(session)
        assert session._thread is not None
        assert session._thread.daemon is True

    def test_start_twice_raises(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        _wait_for_terminal(session)
        with pytest.raises(RuntimeError):
            session.start()


# ── AC3: Emits ordered SessionEvents ──────────────────────────────────────

class TestEventOrdering:
    def test_normal_run_emits_ordered_events(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        events = _collect_all_events(session)

        types = [e.event_type for e in events]
        # Must start with SESSION_STARTED
        assert types[0] == SESSION_STARTED
        # Must contain STATUS_CHANGED for STARTING and RUNNING
        assert STATUS_CHANGED in types
        # Must contain OUTPUT_CHUNK events
        assert OUTPUT_CHUNK in types
        # Must end with COMPLETED
        assert types[-1] == COMPLETED

        # All events share the same session_id
        for e in events:
            assert e.session_id == session.session_id

    def test_events_have_timestamps(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        events = _collect_all_events(session)
        for e in events:
            assert e.timestamp_utc  # non-empty ISO string


# ── AC4: drain_events() works without UI ──────────────────────────────────

class TestDrainEvents:
    def test_drain_returns_list_without_ui(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        _wait_for_terminal(session)
        time.sleep(0.05)
        events = session.drain_events()
        assert isinstance(events, list)
        assert all(isinstance(e, SessionEvent) for e in events)

    def test_drain_empties_queue(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        _wait_for_terminal(session)
        time.sleep(0.05)
        first = session.drain_events()
        second = session.drain_events()
        assert len(first) > 0
        assert len(second) == 0


# ── AC5: request_interrupt() causes cooperative pause ─────────────────────

class TestInterrupt:
    def test_interrupt_pauses_session(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        # Give it a moment to start running
        _wait_for_state(session, SessionState.RUNNING)
        session.request_interrupt()
        assert _wait_for_state(session, SessionState.PAUSED_FOR_OPERATOR)


# ── AC6: send_instruction() resumes paused session ───────────────────────

class TestSendInstruction:
    def test_instruction_resumes_and_completes(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        _wait_for_state(session, SessionState.RUNNING)
        session.request_interrupt()
        assert _wait_for_state(session, SessionState.PAUSED_FOR_OPERATOR)

        session.send_instruction("Continue with adjusted approach")
        assert _wait_for_terminal(session)

        # Should have completed successfully
        assert session.state == SessionState.COMPLETED

        # Instruction should be in events
        events = session.drain_events()
        instruction_events = [
            e for e in events if e.event_type == INSTRUCTION_RECEIVED
        ]
        assert len(instruction_events) == 1
        assert instruction_events[0].payload["instruction"] == "Continue with adjusted approach"


# ── AC7: cancel_and_discard() terminates cleanly ─────────────────────────

class TestCancelAndDiscard:
    def test_cancel_from_running(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        _wait_for_state(session, SessionState.RUNNING)
        session.cancel_and_discard()
        assert _wait_for_terminal(session)
        assert session.state == SessionState.DISCARDED

    def test_cancel_from_paused(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        assert _wait_for_state(session, SessionState.RUNNING)
        session.request_interrupt()
        assert _wait_for_state(session, SessionState.PAUSED_FOR_OPERATOR)
        session.cancel_and_discard()
        # A discard passes through CANCELLED before reaching the requested state.
        assert _wait_for_state(session, SessionState.DISCARDED)

    def test_cancel_produces_discarded_result(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        _wait_for_state(session, SessionState.RUNNING)
        session.cancel_and_discard()
        _wait_for_terminal(session)
        result = session.get_result()
        assert result is not None
        assert result.discarded is True
        assert result.success is False
        assert result.final_state == "DISCARDED"


# ── AC8: Terminal results are immutable MissionResult ─────────────────────

class TestMissionResult:
    def test_completed_result_is_immutable(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        _wait_for_terminal(session)
        result = session.get_result()
        assert result is not None
        assert isinstance(result, MissionResult)
        assert result.success is True
        assert result.discarded is False
        assert result.final_state == "COMPLETED"
        assert len(result.transcript) > 0
        assert result.report != ""
        # Frozen — cannot mutate
        with pytest.raises(AttributeError):
            result.success = False  # type: ignore[misc]

    def test_discarded_result_is_immutable(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        _wait_for_state(session, SessionState.RUNNING)
        session.cancel_and_discard()
        _wait_for_terminal(session)
        result = session.get_result()
        assert result is not None
        assert isinstance(result, MissionResult)
        assert result.discarded is True

    def test_result_none_before_terminal(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        assert session.get_result() is None


# ── AC9: Compile check (implicit — this file importing is the test) ──────

class TestCompile:
    def test_all_phase1_modules_import(self) -> None:
        for module_name in (
            "core.events",
            "core.work_chunk",
            "core.profiles",
            "core.results",
            "core.session",
        ):
            mod = importlib.import_module(module_name)
            assert mod is not None


# ── AC10: No UI imports in core session code ──────────────────────────────

class TestNoUIImports:
    def test_session_module_has_no_tk_imports(self) -> None:
        import core.session as mod
        source_path = mod.__file__
        assert source_path is not None
        source = Path(source_path).read_text(encoding="utf-8")
        lines = source.splitlines()
        for line in lines:
            stripped = line.strip()
            assert not stripped.startswith("import tkinter"), f"Found: {stripped}"
            assert not stripped.startswith("from tkinter"), f"Found: {stripped}"
        assert "_set_status(" not in source

    def test_events_module_has_no_tk_imports(self) -> None:
        import core.events as mod
        source_path = mod.__file__
        assert source_path is not None
        source = Path(source_path).read_text(encoding="utf-8")
        assert "tkinter" not in source.lower()


# ── Immutable contract tests ──────────────────────────────────────────────

class TestImmutableContracts:
    def test_work_chunk_frozen(self) -> None:
        chunk = _make_chunk()
        with pytest.raises(AttributeError):
            chunk.title = "modified"  # type: ignore[misc]

    def test_mission_profile_frozen(self) -> None:
        profile = _make_profile()
        with pytest.raises(AttributeError):
            profile.goal = "modified"  # type: ignore[misc]

    def test_session_event_frozen(self) -> None:
        event = SessionEvent(session_id="x", event_type="test")
        with pytest.raises(AttributeError):
            event.event_type = "modified"  # type: ignore[misc]

    def test_mission_result_frozen(self) -> None:
        result = MissionResult(
            session_id="x", chunk_id="c", goal="g",
            final_state="COMPLETED", success=True, discarded=False,
        )
        with pytest.raises(AttributeError):
            result.success = False  # type: ignore[misc]

    def test_event_payloads_are_primitive(self) -> None:
        session = WorkerSession(_make_chunk(), _make_profile())
        session.start()
        events = _collect_all_events(session)
        for event in events:
            assert isinstance(event.payload, dict)
            for key, val in event.payload.items():
                assert isinstance(key, str)
                assert isinstance(val, (str, int, float, bool, type(None), list, dict)), (
                    f"Non-primitive payload value: {key}={val!r} ({type(val).__name__})"
                )
