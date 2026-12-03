"""Tests for D132 — P0 Data Loss & Telemetry Stabilization.

Covers:
Part 1 — TURN_COMPLETED event emitted per turn, incremental persistence
Part 2 — Schema v6 (cost_usd column on turns)
Part 3 — TTS stop exit code suppression (structural)
Part 4 — Session binding invariant
"""
from __future__ import annotations

import sqlite3
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from core.events import COMPLETED, TURN_COMPLETED
from core.profiles import MissionProfile
from core.session import _TERMINAL_STATES, SessionState, WorkerSession
from core.session_executor import SessionTurnResult
from core.work_chunk import WorkChunk
from persistence.migrations import CURRENT_VERSION, get_current_version, run_migrations

# ── Helpers ───────────────────────────────────────────────────────────────


def _make_chunk() -> WorkChunk:
    return WorkChunk(
        chunk_id="d132-chunk",
        parent_job_id="d132-job",
        title="D132 Test",
        objective="Test persistence",
        context="",
    )


def _make_auto_profile(*, max_turns: int = 5) -> MissionProfile:
    return MissionProfile(
        profile_id="d132-prof",
        goal="Test incremental persistence",
        provider="fake_a",
        model="test-model",
        system_prompt="Test prompt",
        operator_seed_instructions="",
        autonomous=True,
        max_auto_turns=max_turns,
        provider_rotation=("fake_a", "fake_b"),
    )


def _wait_terminal(session: WorkerSession, timeout: float = 10.0) -> SessionState:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = session.state
        if state in _TERMINAL_STATES:
            return state
        time.sleep(0.02)
    return session.state


class _TrackingExecutor:
    """Executor that tracks calls and optionally emits [[DONE]]."""

    def __init__(self, *, done_at: int | None = None) -> None:
        self.calls: list[str] = []
        self._done_at = done_at

    def make(self, provider_name: str) -> Callable[..., SessionTurnResult]:
        tracker = self

        def _exec(
            *,
            system_prompt: str,
            transcript_context: tuple[str, ...],
            objective: str,
            on_chunk: Callable[[str], None] | None = None,
            stop_event: threading.Event | None = None,
        ) -> SessionTurnResult:
            turn = len(tracker.calls)
            tracker.calls.append(provider_name)
            text = f"Response from {provider_name} turn {turn}"
            if tracker._done_at is not None and turn >= tracker._done_at:
                text += " [[DONE]]"
            return SessionTurnResult(
                success=True, text=text, output_tokens=10,
                provider=provider_name, model_id="test-model",
            )

        return _exec


# ── Part 1: TURN_COMPLETED event ─────────────────────────────────────────


class TestTurnCompletedEvent:

    def test_autonomous_emits_turn_completed_per_turn(self) -> None:
        """Each provider turn must emit a TURN_COMPLETED event."""
        tracker = _TrackingExecutor(done_at=3)
        session = WorkerSession(
            _make_chunk(), _make_auto_profile(max_turns=10),
            executor_factory=tracker.make,
        )
        session.start()
        _wait_terminal(session)

        events = session.drain_events()
        turn_events = [e for e in events if e.event_type == TURN_COMPLETED]
        # Should have one per turn executed (up to [[DONE]])
        assert len(turn_events) >= 3
        # Each should contain provider and text
        for ev in turn_events:
            assert ev.payload.get("text")
            assert ev.payload.get("provider")
            assert ev.payload.get("turn_number")

    def test_turn_completed_contains_full_text(self) -> None:
        """TURN_COMPLETED payload.text must be the full provider response, not a summary."""
        tracker = _TrackingExecutor(done_at=1)
        session = WorkerSession(
            _make_chunk(), _make_auto_profile(max_turns=5),
            executor_factory=tracker.make,
        )
        session.start()
        _wait_terminal(session)

        events = session.drain_events()
        turn_events = [e for e in events if e.event_type == TURN_COMPLETED]
        assert len(turn_events) >= 1
        text = str(turn_events[0].payload.get("text", ""))
        assert "Response from" in text
        assert "Completed" not in text  # NOT a summary line

    def test_completed_event_still_fires(self) -> None:
        """COMPLETED event should still fire after all TURN_COMPLETED events."""
        tracker = _TrackingExecutor(done_at=2)
        session = WorkerSession(
            _make_chunk(), _make_auto_profile(max_turns=5),
            executor_factory=tracker.make,
        )
        session.start()
        _wait_terminal(session)

        events = session.drain_events()
        completed = [e for e in events if e.event_type == COMPLETED]
        assert len(completed) == 1

    def test_max_turns_still_emits_all_turn_events(self) -> None:
        """Even at safety cap, every turn should have emitted TURN_COMPLETED."""
        tracker = _TrackingExecutor(done_at=None)
        session = WorkerSession(
            _make_chunk(), _make_auto_profile(max_turns=4),
            executor_factory=tracker.make,
        )
        session.start()
        _wait_terminal(session)

        events = session.drain_events()
        turn_events = [e for e in events if e.event_type == TURN_COMPLETED]
        assert len(turn_events) == 4


# ── Part 2: Schema v6 ────────────────────────────────────────────────────


class TestSchemaV6:

    def test_v6_migration_is_registered(self) -> None:
        from persistence.migrations import _MIGRATIONS, _migration_v6

        assert (6, _migration_v6) in _MIGRATIONS

    def test_migration_adds_cost_column(self) -> None:
        """Full migration from scratch should produce cost_usd column."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row
            run_migrations(conn)
            assert get_current_version(conn) == CURRENT_VERSION

            # Verify column exists
            conn.execute(
                "INSERT INTO sessions (id, name, objective, created_at, updated_at) "
                "VALUES ('s1', 'test', '', '2024-01-01', '2024-01-01')"
            )
            conn.execute(
                "INSERT INTO turns (session_id, speaker, role, text, created_at, cost_usd) "
                "VALUES ('s1', 'user', 'user', 'hello', '2024-01-01', 0.0042)"
            )
            row = conn.execute(
                "SELECT cost_usd FROM turns WHERE session_id='s1'"
            ).fetchone()
            assert abs(row["cost_usd"] - 0.0042) < 1e-6
            conn.close()

    def test_v5_to_v6_migration(self) -> None:
        """Upgrade from v5 schema should add cost_usd with default 0.0."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row

            # Create v5 schema manually
            conn.executescript("""
                CREATE TABLE schema_version (version INTEGER NOT NULL);
                INSERT INTO schema_version (version) VALUES (5);
                CREATE TABLE sessions (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL,
                    objective TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    active_pack_id TEXT,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    total_input_tokens INTEGER NOT NULL DEFAULT 0,
                    total_output_tokens INTEGER NOT NULL DEFAULT 0,
                    total_cost_usd REAL NOT NULL DEFAULT 0.0,
                    total_tts_cost_usd REAL NOT NULL DEFAULT 0.0,
                    total_tts_input_tokens INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    speaker TEXT NOT NULL, role TEXT NOT NULL,
                    text TEXT NOT NULL, created_at TEXT NOT NULL,
                    token_count INTEGER NOT NULL DEFAULT 0,
                    plugin_name TEXT,
                    visibility TEXT NOT NULL DEFAULT 'user',
                    FOREIGN KEY (session_id) REFERENCES sessions(id)
                );
                INSERT INTO sessions (id, name, created_at, updated_at)
                    VALUES ('s1', 'old', '2024-01-01', '2024-01-01');
                INSERT INTO turns (session_id, speaker, role, text, created_at)
                    VALUES ('s1', 'user', 'user', 'pre-existing', '2024-01-01');
            """)

            assert get_current_version(conn) == 5
            run_migrations(conn)
            assert get_current_version(conn) == CURRENT_VERSION

            row = conn.execute(
                "SELECT cost_usd FROM turns WHERE session_id='s1'"
            ).fetchone()
            assert row["cost_usd"] == 0.0
            conn.close()


# ── Part 3: TTS stop suppression (structural) ────────────────────────────


class TestTTSStopSuppression:

    def test_expected_exit_codes_suppressed(self) -> None:
        """The play method should suppress exit codes 1/9/15 when stop was requested."""
        import inspect

        from services.tts_service import OpenAITTSBackend

        source = inspect.getsource(OpenAITTSBackend._play_audio_bytes)
        assert "returncode in (1, 9, 15)" in source
        assert "_stop_event.is_set()" in source
        assert "log.debug" in source


# ── Part 4: Session binding invariant ─────────────────────────────────────


class TestSessionBindingInvariant:

    def test_turn_completed_payload_enables_session_binding(self) -> None:
        """TURN_COMPLETED events must carry provider/text for the parent
        to commit to the ACTIVE conversation session_id."""
        tracker = _TrackingExecutor(done_at=1)
        session = WorkerSession(
            _make_chunk(), _make_auto_profile(max_turns=5),
            executor_factory=tracker.make,
        )
        session.start()
        _wait_terminal(session)

        events = session.drain_events()
        turn_events = [e for e in events if e.event_type == TURN_COMPLETED]
        assert len(turn_events) >= 1

        # The parent (_poll_active_session) uses these to call
        # _svc.finalize_stream_turn() which writes to the active
        # conversation session_id, NOT the worker's runtime session_id
        ev = turn_events[0]
        assert "text" in ev.payload
        assert "provider" in ev.payload
        assert "output_tokens" in ev.payload

    def test_poll_handler_uses_svc_finalize(self) -> None:
        """_poll_active_session must call _svc.finalize_stream_turn for TURN_COMPLETED."""
        pytest.importorskip("tkinter")
        import inspect

        from ui.app import DualLLMWorkbench

        source = inspect.getsource(DualLLMWorkbench._poll_active_session)
        assert "TURN_COMPLETED" in source
        assert "finalize_stream_turn" in source
        assert "_persist_session_usage" in source
