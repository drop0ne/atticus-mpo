"""Tests for Phase 2 Worker Window (D123).

Headless-safe: uses a withdrawn Tk root and calls _poll_events()
directly rather than relying on interactive UI automation.
Tests are skipped on environments without tkinter (headless CI).
"""
from __future__ import annotations

import contextlib
import time

import pytest

tk = pytest.importorskip("tkinter")

from core.events import ERROR_RAISED, SessionEvent  # noqa: E402
from core.profiles import MissionProfile  # noqa: E402
from core.session import SessionState, WorkerSession  # noqa: E402
from core.work_chunk import WorkChunk  # noqa: E402
from ui.worker_window import _ACTIVE_STATES, WorkerWindow  # noqa: E402

# ── Helpers ───────────────────────────────────────────────────────────────


def _make_chunk() -> WorkChunk:
    return WorkChunk(
        chunk_id="test-chunk-w",
        parent_job_id="test-job-w",
        title="Window Test Task",
        objective="Test the worker window",
        context="Unit test",
    )


def _make_profile() -> MissionProfile:
    return MissionProfile(
        profile_id="test-profile-w",
        goal="Test window",
        provider="stub",
        model="stub-model",
        system_prompt="Test.",
        operator_seed_instructions="Run.",
    )


@pytest.fixture()
def root():
    """Withdrawn Tk root for headless testing."""
    r = tk.Tk()
    r.withdraw()
    yield r
    with contextlib.suppress(tk.TclError):
        r.destroy()


@pytest.fixture()
def session():
    """An already-started WorkerSession."""
    s = WorkerSession(_make_chunk(), _make_profile())
    s.start()
    return s


@pytest.fixture()
def window(root, session):
    """WorkerWindow bound to a live session."""
    w = WorkerWindow(root, session, _make_chunk(), _make_profile())
    yield w
    with contextlib.suppress(tk.TclError):
        w.destroy()


# ── AC: Window can be instantiated ───────────────────────────────────────


class TestInstantiation:
    def test_creates_worker_window(self, root, session) -> None:
        chunk = _make_chunk()
        profile = _make_profile()
        win = WorkerWindow(root, session, chunk, profile)
        assert win.winfo_exists()
        win.destroy()

    def test_window_title_contains_chunk_title(self, window) -> None:
        assert "Window Test Task" in window.title()


# ── AC: Event polling updates widgets ─────────────────────────────────────


class TestEventPolling:
    def test_output_chunk_appends_to_transcript(self, window) -> None:
        # Let the session run briefly
        time.sleep(0.15)
        window._poll_events()

        # Transcript should have content from stub loop
        content = window._transcript.get("1.0", tk.END).strip()
        assert len(content) > 0
        assert "[stub]" in content

    def test_status_changed_updates_label(self, window) -> None:
        time.sleep(0.05)
        window._poll_events()

        # State label should reflect some session state
        label_text = window._state_label.cget("text")
        assert label_text != ""

    def test_completed_event_shows_in_transcript(self, window, session) -> None:
        # Wait for session to complete
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if session.state == SessionState.COMPLETED:
                break
            time.sleep(0.02)

        # Poll to process all remaining events
        window._poll_events()
        time.sleep(0.05)
        window._poll_events()

        content = window._transcript.get("1.0", tk.END)
        assert "[completed]" in content

    def test_error_event_shows_in_transcript(self, root) -> None:
        chunk = _make_chunk()
        profile = _make_profile()
        session = WorkerSession(chunk, profile)
        session.start()

        win = WorkerWindow(root, session, chunk, profile)

        # Inject an error event manually into the session queue
        session._event_queue.put(SessionEvent(
            session_id=session.session_id,
            event_type=ERROR_RAISED,
            payload={"error": "Test error message"},
        ))

        win._poll_events()
        content = win._transcript.get("1.0", tk.END)
        assert "[ERROR]" in content
        assert "Test error message" in content
        win.destroy()


# ── AC: Command dispatch ──────────────────────────────────────────────────


class TestCommandDispatch:
    def test_interrupt_calls_session(self, window, session) -> None:
        # Wait for RUNNING
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if session.state == SessionState.RUNNING:
                break
            time.sleep(0.01)

        window._on_interrupt()
        # Interrupt flag should be set
        assert session._interrupt.is_set()

    def test_send_instruction(self, window, session) -> None:
        # Wait for RUNNING, then interrupt to pause
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if session.state == SessionState.RUNNING:
                break
            time.sleep(0.01)

        session.request_interrupt()

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if session.state == SessionState.PAUSED_FOR_OPERATOR:
                break
            time.sleep(0.01)

        # Insert instruction text and send
        window._instruction_entry.insert("1.0", "Test instruction")
        window._on_send()

        # Entry should be cleared after send
        remaining = window._instruction_entry.get("1.0", tk.END).strip()
        assert remaining == ""

    def test_send_empty_does_nothing(self, window) -> None:
        # Entry is empty — send should be a no-op
        window._on_send()
        # No crash, no exception — that's the test

    def test_cancel_calls_session(self, window, session) -> None:
        window._cancel_btn.invoke()
        assert session._cancel.is_set()
        assert not window.winfo_exists()


# ── AC: Button state sync ─────────────────────────────────────────────────


class TestButtonStates:
    def test_buttons_disabled_when_terminal(self, root) -> None:
        chunk = _make_chunk()
        profile = _make_profile()
        session = WorkerSession(chunk, profile)
        session.start()

        # Wait for completion
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if session.state == SessionState.COMPLETED:
                break
            time.sleep(0.02)

        win = WorkerWindow(root, session, chunk, profile)
        # Drain events and sync
        win._poll_events()

        assert str(win._interrupt_btn.cget("state")) == "disabled"
        assert str(win._cancel_btn.cget("state")) == "disabled"
        win.destroy()


# ── AC: Elapsed timer ─────────────────────────────────────────────────────


class TestElapsedTimer:
    def test_elapsed_label_updates(self, window) -> None:
        # Initial state
        text = window._elapsed_label.cget("text")
        assert ":" in text  # e.g. "0:00"


# ── AC: Close policy ─────────────────────────────────────────────────────


class TestClosePolicy:
    def test_terminal_session_closes_directly(self, root) -> None:
        chunk = _make_chunk()
        profile = _make_profile()
        session = WorkerSession(chunk, profile)
        session.start()

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if session.state == SessionState.COMPLETED:
                break
            time.sleep(0.02)

        win = WorkerWindow(root, session, chunk, profile)
        win._poll_events()

        # _on_close should close without dialog for terminal state
        win._on_close()
        assert not win.winfo_exists()

    def test_active_states_set_is_correct(self) -> None:
        """Verify the active states set matches the spec."""
        expected = {
            SessionState.STARTING,
            SessionState.RUNNING,
            SessionState.INTERRUPT_REQUESTED,
            SessionState.PAUSED_FOR_OPERATOR,
            SessionState.RESUMING,
            SessionState.COMPLETING,
        }
        assert expected == _ACTIVE_STATES


# ── AC: No provider imports ───────────────────────────────────────────────


class TestNoProviderImports:
    def test_worker_window_has_no_provider_imports(self) -> None:
        from pathlib import Path

        import ui.worker_window as mod
        source_path = mod.__file__
        assert source_path is not None
        source = Path(source_path).read_text(encoding="utf-8")
        for line in source.splitlines():
            stripped = line.strip()
            assert not stripped.startswith("from providers"), f"Found: {stripped}"
            assert not stripped.startswith("import providers"), f"Found: {stripped}"
