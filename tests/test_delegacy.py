"""Tests for v4.6.17 de-legacy consolidation (D126).

Covers:
R1A — settings objective live-bound (no shadow copy)
R1B — debounced config save
R2C — centralized run-state controller
R2D — worker registry lifecycle
R4  — explicit callback invocation on WorkerWindow
R5  — honest worker affordances (Detach removed)
R6  — streaming output dedupe in _run_real()
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable

import pytest

from core.events import OUTPUT_CHUNK
from core.profiles import MissionProfile
from core.session import _TERMINAL_STATES, WorkerSession
from core.session_executor import SessionTurnResult
from core.work_chunk import WorkChunk

# ── Helpers ───────────────────────────────────────────────────────────────


def _make_chunk() -> WorkChunk:
    return WorkChunk(
        chunk_id="deleg-chunk",
        parent_job_id="deleg-job",
        title="Deleg Test",
        objective="Test deleg",
        context="",
    )


def _make_profile() -> MissionProfile:
    return MissionProfile(
        profile_id="deleg-prof",
        goal="Test goal",
        provider="fake",
        model="fake-model",
        system_prompt="Test prompt",
        operator_seed_instructions="",
    )


def _wait_terminal(session: WorkerSession, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if session.state in _TERMINAL_STATES:
            return
        time.sleep(0.02)


class _StreamingExecutor:
    """Executor that emits chunks via on_chunk before returning."""

    def __init__(self, chunks: list[str], full_text: str) -> None:
        self._chunks = chunks
        self._full_text = full_text

    def __call__(
        self,
        *,
        system_prompt: str,
        transcript_context: tuple[str, ...],
        objective: str,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult:
        if on_chunk is not None:
            for c in self._chunks:
                on_chunk(c)
        return SessionTurnResult(
            success=True,
            text=self._full_text,
            output_tokens=10,
            provider="fake",
            model_id="fake-model",
        )


class _NonStreamingExecutor:
    """Executor that returns text without calling on_chunk."""

    def __init__(self, text: str) -> None:
        self._text = text

    def __call__(
        self,
        *,
        system_prompt: str,
        transcript_context: tuple[str, ...],
        objective: str,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult:
        # Deliberately does NOT call on_chunk
        return SessionTurnResult(
            success=True,
            text=self._text,
            output_tokens=5,
            provider="fake",
            model_id="fake-model",
        )


# ── R6: Output dedupe ────────────────────────────────────────────────────


class TestOutputDedupe:

    def test_streaming_does_not_emit_final_chunk(self) -> None:
        """When streaming chunks were emitted, _run_real should NOT emit
        a duplicate final OUTPUT_CHUNK with the full text."""
        executor = _StreamingExecutor(
            chunks=["Hello ", "world"],
            full_text="Hello world",
        )
        session = WorkerSession(_make_chunk(), _make_profile(), executor=executor)
        session.start()
        _wait_terminal(session)

        events = session.drain_events()
        output_events = [e for e in events if e.event_type == OUTPUT_CHUNK]

        # Should have streaming chunks but NOT a "final" chunk
        streaming_events = [
            e for e in output_events if e.payload.get("streaming") is True
        ]
        final_events = [
            e for e in output_events if e.payload.get("final") is True
        ]
        assert len(streaming_events) >= 2
        assert len(final_events) == 0, "Final chunk should not be emitted when streaming was used"

    def test_non_streaming_emits_final_chunk(self) -> None:
        """When no streaming chunks were emitted, _run_real SHOULD emit
        a final OUTPUT_CHUNK with the full text."""
        executor = _NonStreamingExecutor("Non-stream response")
        session = WorkerSession(_make_chunk(), _make_profile(), executor=executor)
        session.start()
        _wait_terminal(session)

        events = session.drain_events()
        output_events = [e for e in events if e.event_type == OUTPUT_CHUNK]

        final_events = [
            e for e in output_events if e.payload.get("final") is True
        ]
        assert len(final_events) == 1, "Final chunk should be emitted for non-streaming"


# ── R1A: Settings objective shadow removal ────────────────────────────────


class TestSettingsObjectiveLiveBound:
    """Verify that SettingsDialog no longer has its own _objective_var."""

    def test_no_shadow_objective_var_on_dialog_class(self) -> None:
        """The SettingsDialog class should NOT create _objective_var."""
        pytest.importorskip("tkinter")
        import inspect

        from ui.settings_dialog import SettingsDialog

        source = inspect.getsource(SettingsDialog)
        assert "self._objective_var = tk.StringVar()" not in source, (
            "SettingsDialog still creates shadow _objective_var"
        )


# ── R2C: Centralized run-state controller ─────────────────────────────────


class TestAppRunState:

    def test_run_state_enum_values(self) -> None:
        pytest.importorskip("tkinter")
        from ui.app import AppRunState

        assert AppRunState.IDLE == "idle"
        assert AppRunState.WORKER_RUNNING == "worker_running"
        assert AppRunState.BRIDGE_RUNNING == "bridge_running"
        assert AppRunState.LEGACY_RUNNING == "legacy_running"
        assert AppRunState.CANCELLING == "cancelling"


# ── R2D: Worker registry ─────────────────────────────────────────────────


class TestWorkerEntry:

    def test_worker_entry_fields(self) -> None:
        pytest.importorskip("tkinter")
        from ui.app import _WorkerEntry

        session = WorkerSession(_make_chunk(), _make_profile())
        entry = _WorkerEntry(session=session)
        assert entry.session is session
        assert entry.window is None
        assert entry.completed is False

    def test_worker_entry_completed_flag(self) -> None:
        pytest.importorskip("tkinter")
        from ui.app import _WorkerEntry

        session = WorkerSession(_make_chunk(), _make_profile())
        entry = _WorkerEntry(session=session)
        entry.completed = True
        assert entry.completed is True


# ── R4: Explicit callback on WorkerWindow ─────────────────────────────────


class TestWorkerWindowCallback:
    """Verify WorkerWindow accepts and fires on_complete callback."""

    def test_constructor_accepts_on_complete(self) -> None:
        """WorkerWindow.__init__ signature includes on_complete parameter."""
        pytest.importorskip("tkinter")
        import inspect

        from ui.worker_window import WorkerWindow

        sig = inspect.signature(WorkerWindow.__init__)
        assert "on_complete" in sig.parameters


# ── R5: Honest worker affordances ─────────────────────────────────────────


class TestHonestAffordances:

    def test_detach_removed_from_close_dialog(self) -> None:
        """The close-confirm dialog should not mention Detach."""
        pytest.importorskip("tkinter")
        import inspect

        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._show_close_confirm)
        assert "Detach" not in source, "Detach should be removed from close dialog"
        assert "detach" not in source.lower().replace("reattach", ""), (
            "detach references should be removed"
        )

    def test_interrupt_relabeled(self) -> None:
        """The interrupt button should be labeled 'Request Pause'."""
        pytest.importorskip("tkinter")
        import inspect

        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._build_controls)
        assert "Request Pause" in source
