"""Tests for v4.7.1 Worker UX & State Stabilization (D128).

Covers:
Part 1 — Button labels, lifecycle closure, cancel semantics
Part 2 — Transcript normalization (streaming buffer, dedupe)
Part 3 — State audit logging (structural)
"""
from __future__ import annotations

import inspect
import threading
import time
from collections.abc import Callable

import pytest

from core.events import OUTPUT_CHUNK
from core.profiles import MissionProfile
from core.session import _TERMINAL_STATES, SessionState, WorkerSession
from core.session_executor import SessionTurnResult
from core.work_chunk import WorkChunk

# ── Helpers ───────────────────────────────────────────────────────────────


def _make_chunk() -> WorkChunk:
    return WorkChunk(
        chunk_id="v471-chunk",
        parent_job_id="v471-job",
        title="v4.7.1 Test",
        objective="Test UX",
        context="",
    )


def _make_profile(*, multi_turn: bool = False) -> MissionProfile:
    return MissionProfile(
        profile_id="v471-prof",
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


class _StreamingExecutor:
    """Executor that calls on_chunk multiple times before returning."""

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


class _SimpleExecutor:
    """Executor that returns a simple response."""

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
            success=True,
            text="Simple response",
            output_tokens=5,
            provider="fake",
            model_id="fake-model",
        )


# ── Part 1: Button labels & lifecycle ─────────────────────────────────────


class TestButtonLabels:
    """Verify correct button labels (typo fix: && → &)."""

    def test_no_double_ampersand_in_worker_window(self) -> None:
        """WorkerWindow source must not contain 'Cancel && Discard'."""
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow)
        assert "Cancel && Discard" not in source
        assert "Cancel & Discard" in source

    def test_send_button_label(self) -> None:
        """Send button should be labeled 'Send' (not 'Send As Is')."""
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._build_controls)
        assert '"Send"' in source or "'Send'" in source
        assert "Send As Is" not in source

    def test_send_to_main_button_exists(self) -> None:
        """WorkerWindow must have a 'Send to Main Chat' button."""
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._build_controls)
        assert "Send to Main Chat" in source


class TestCancelLifecycle:
    """Cancel & Discard must: cancel, NOT merge, close window."""

    def test_on_cancel_discard_calls_cancel(self) -> None:
        """_on_cancel_discard must call session.cancel_and_discard()."""
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._on_cancel_discard)
        assert "cancel_and_discard" in source

    def test_on_cancel_discard_calls_cleanup(self) -> None:
        """_on_cancel_discard must close the window."""
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._on_cancel_discard)
        assert "_cleanup_and_close" in source

    def test_on_cancel_discard_fires_on_cancel_callback(self) -> None:
        """_on_cancel_discard must fire the on_cancel callback (not on_complete)."""
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._on_cancel_discard)
        assert "_on_cancel" in source
        assert "_on_complete" not in source


# ── Part 1: Send state constraint ─────────────────────────────────────────


class TestSendStateConstraint:
    """Send must auto-pause before enqueuing if RUNNING."""

    def test_send_triggers_pause_if_running(self) -> None:
        """_on_send must call request_interrupt when state is RUNNING."""
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._on_send)
        assert "request_interrupt" in source
        assert "RUNNING" in source


# ── Part 1: Send to Main Chat payload constraint ──────────────────────────


class TestSendToMainPayload:
    """Send to Main Chat must use selection or last completed turn."""

    def test_payload_checks_selection_first(self) -> None:
        """_on_send_to_main_chat must check SEL_FIRST before last turn."""
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._on_send_to_main_chat)
        assert "SEL_FIRST" in source
        assert "_last_assistant_turn" in source


# ── Part 2: Transcript normalization ──────────────────────────────────────


class TestTranscriptNormalization:
    """Worker transcript must buffer and format turns, not dump raw chunks."""

    def test_stream_buffer_exists(self) -> None:
        """WorkerWindow must have a stream buffer for chunk accumulation."""
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow.__init__)
        assert "_stream_buffer" in source
        assert "_streaming_active" in source

    def test_commit_stream_buffer_replaces_preview(self) -> None:
        """_commit_stream_buffer must replace streaming preview with formatted turn."""
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._commit_stream_buffer)
        assert "role_header" in source  # formatted turn rendering
        assert "_streaming_active = False" in source  # resets state

    def test_streaming_dedupe_in_event_handler(self) -> None:
        """OUTPUT_CHUNK handler must distinguish streaming vs final."""
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._handle_event)
        assert "is_streaming" in source
        assert "is_final" in source
        assert "_stream_buffer" in source


# ── Part 2: Output dedupe (headless verification) ─────────────────────────


class TestOutputDedupeHeadless:
    """Verify the session-level dedupe still works (from v4.7.0)."""

    def test_streaming_executor_no_final_chunk(self) -> None:
        """When streaming was used, no final OUTPUT_CHUNK should be emitted."""
        executor = _StreamingExecutor(
            chunks=["Hello ", "world"],
            full_text="Hello world",
        )
        session = WorkerSession(_make_chunk(), _make_profile(), executor=executor)
        session.start()
        _wait_terminal(session)

        events = session.drain_events()
        output_events = [e for e in events if e.event_type == OUTPUT_CHUNK]
        final_events = [e for e in output_events if e.payload.get("final") is True]
        assert len(final_events) == 0


# ── Part 3: State audit logging (structural) ──────────────────────────────


class TestStateAuditLogging:
    """Verify structured logging exists in key lifecycle points."""

    def test_worker_window_logs_on_open(self) -> None:
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow.__init__)
        assert "log.info" in source
        assert "session_id" in source

    def test_worker_window_logs_on_close(self) -> None:
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._cleanup_and_close)
        assert "log.info" in source

    def test_worker_window_logs_cancel(self) -> None:
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._on_cancel_discard)
        assert "log.info" in source

    def test_app_run_state_logs_transitions(self) -> None:
        pytest.importorskip("tkinter")
        from ui.app import DualLLMWorkbench

        source = inspect.getsource(DualLLMWorkbench._set_run_state)
        assert "log.info" in source
        assert "AppRunState" in source

    def test_app_worker_complete_logs_merge_decision(self) -> None:
        pytest.importorskip("tkinter")
        from ui.app import DualLLMWorkbench

        source = inspect.getsource(DualLLMWorkbench._on_worker_complete)
        assert "COMMITTED" in source
        assert "DISCARDED" in source


# ── Part 3: Callback signatures ──────────────────────────────────────────


class TestCallbackSignatures:
    """Verify WorkerWindow accepts all required callbacks."""

    def test_on_cancel_callback(self) -> None:
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        sig = inspect.signature(WorkerWindow.__init__)
        assert "on_cancel" in sig.parameters

    def test_on_send_to_main_callback(self) -> None:
        pytest.importorskip("tkinter")
        from ui.worker_window import WorkerWindow

        sig = inspect.signature(WorkerWindow.__init__)
        assert "on_send_to_main" in sig.parameters
