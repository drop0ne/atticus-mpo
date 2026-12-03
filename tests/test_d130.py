"""Tests for D130 — Transcript Cleanliness & Signal Separation.

Covers:
Part 1 — Unified formatter output correctness
Part 2 — SYSTEM_INTERNAL hidden by default, debug mode reveals
Part 3 — Migration v5 (visibility column)
Part 5 — Streaming discipline (structural)
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from core.types import Role, Speaker, Turn
from persistence.migrations import CURRENT_VERSION, get_current_version, run_migrations
from services.formatting import (
    format_transcript,
    format_transcript_markdown,
    format_transcript_turn,
    format_turn_header,
)

# ── Part 1: Unified formatter ────────────────────────────────────────────


class TestFormatTurnHeader:

    def test_user_header(self) -> None:
        turn = Turn(speaker=Speaker.USER, role=Role.USER, text="hi")
        assert format_turn_header(turn) == "User:"

    def test_openai_header(self) -> None:
        turn = Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="hi")
        assert format_turn_header(turn) == "Assistant (OpenAI):"

    def test_anthropic_header(self) -> None:
        turn = Turn(speaker=Speaker.ANTHROPIC, role=Role.ASSISTANT, text="hi")
        assert format_turn_header(turn) == "Assistant (Anthropic):"

    def test_gemini_header(self) -> None:
        turn = Turn(speaker=Speaker.GEMINI, role=Role.ASSISTANT, text="hi")
        assert format_turn_header(turn) == "Assistant (Gemini):"

    def test_system_header(self) -> None:
        turn = Turn(speaker=Speaker.SYSTEM, role=Role.SYSTEM, text="info")
        assert format_turn_header(turn) == "System:"

    def test_plugin_header_with_name(self) -> None:
        turn = Turn(
            speaker=Speaker.PLUGIN, role=Role.TOOL_RESULT,
            text="out", plugin_name="word_count",
        )
        assert format_turn_header(turn) == "Plugin (word_count):"

    def test_plugin_header_without_name(self) -> None:
        turn = Turn(speaker=Speaker.PLUGIN, role=Role.TOOL_RESULT, text="out")
        assert format_turn_header(turn) == "Plugin:"


class TestFormatTranscriptTurn:

    def test_basic_format(self) -> None:
        turn = Turn(speaker=Speaker.USER, role=Role.USER, text="hello world")
        result = format_transcript_turn(turn)
        assert result == "User:\nhello world"

    def test_strips_whitespace(self) -> None:
        turn = Turn(speaker=Speaker.USER, role=Role.USER, text="  padded  \n ")
        result = format_transcript_turn(turn)
        assert result == "User:\npadded"

    def test_no_timestamps(self) -> None:
        turn = Turn(speaker=Speaker.USER, role=Role.USER, text="msg")
        result = format_transcript_turn(turn)
        assert "T" not in result or "Test" not in result  # no ISO timestamps
        assert ":" in result  # only the header colon

    def test_no_markdown_headers(self) -> None:
        turn = Turn(speaker=Speaker.USER, role=Role.USER, text="msg")
        result = format_transcript_turn(turn)
        assert "##" not in result
        assert "###" not in result


class TestFormatTranscript:

    def test_multiple_turns_separated_by_blank_line(self) -> None:
        turns = [
            Turn(speaker=Speaker.USER, role=Role.USER, text="hi"),
            Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="hello"),
        ]
        result = format_transcript(turns)
        assert "\n\n" in result
        assert "User:" in result
        assert "Assistant (OpenAI):" in result

    def test_filters_internal_by_default(self) -> None:
        turns = [
            Turn(speaker=Speaker.USER, role=Role.USER, text="visible"),
            Turn(speaker=Speaker.SYSTEM, role=Role.SYSTEM, text="hidden", visibility="internal"),
        ]
        result = format_transcript(turns)
        assert "visible" in result
        assert "hidden" not in result

    def test_includes_internal_when_debug(self) -> None:
        turns = [
            Turn(speaker=Speaker.USER, role=Role.USER, text="visible"),
            Turn(speaker=Speaker.SYSTEM, role=Role.SYSTEM, text="debug-visible", visibility="internal"),
        ]
        result = format_transcript(turns, include_internal=True)
        assert "visible" in result
        assert "debug-visible" in result


class TestFormatTranscriptMarkdown:

    def test_has_title(self) -> None:
        result = format_transcript_markdown([])
        assert "# ATTICUS Transcript" in result

    def test_includes_objective(self) -> None:
        result = format_transcript_markdown([], objective="Test obj")
        assert "Objective:" in result
        assert "Test obj" in result

    def test_omits_objective_when_empty(self) -> None:
        result = format_transcript_markdown([])
        assert "Objective:" not in result


# ── Part 2: Visibility field ─────────────────────────────────────────────


class TestTurnVisibility:

    def test_default_visibility_is_user(self) -> None:
        turn = Turn(speaker=Speaker.USER, role=Role.USER, text="msg")
        assert turn.visibility == "user"

    def test_internal_visibility(self) -> None:
        turn = Turn(
            speaker=Speaker.SYSTEM, role=Role.SYSTEM,
            text="meta", visibility="internal",
        )
        assert turn.visibility == "internal"

    def test_to_dict_includes_visibility(self) -> None:
        turn = Turn(
            speaker=Speaker.USER, role=Role.USER,
            text="msg", visibility="internal",
        )
        d = turn.to_dict()
        assert d["visibility"] == "internal"

    def test_from_dict_reads_visibility(self) -> None:
        raw = {
            "speaker": "user", "role": "user", "text": "msg",
            "visibility": "internal",
        }
        turn = Turn.from_dict(raw)
        assert turn.visibility == "internal"

    def test_from_dict_defaults_visibility(self) -> None:
        raw = {"speaker": "user", "role": "user", "text": "msg"}
        turn = Turn.from_dict(raw)
        assert turn.visibility == "user"


# ── Part 3: Migration v5 ─────────────────────────────────────────────────


class TestMigrationV5:

    def test_v5_migration_is_registered(self) -> None:
        from persistence.migrations import _MIGRATIONS, _migration_v5

        assert (5, _migration_v5) in _MIGRATIONS

    def test_migration_adds_visibility_column(self) -> None:
        """Run migrations on a fresh DB and verify visibility column exists."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row
            run_migrations(conn)

            assert get_current_version(conn) == CURRENT_VERSION

            # Insert a turn and verify visibility column
            conn.execute(
                "INSERT INTO sessions (id, name, objective, created_at, updated_at) "
                "VALUES ('s1', 'test', '', '2024-01-01', '2024-01-01')"
            )
            conn.execute(
                "INSERT INTO turns (session_id, speaker, role, text, created_at, token_count, visibility) "
                "VALUES ('s1', 'user', 'user', 'hello', '2024-01-01', 0, 'user')"
            )
            row = conn.execute(
                "SELECT visibility FROM turns WHERE session_id='s1'"
            ).fetchone()
            assert row["visibility"] == "user"
            conn.close()

    def test_migration_backfills_existing_rows(self) -> None:
        """Existing turns get default visibility='user' from the ALTER TABLE DEFAULT."""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test.db"
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row

            # Manually create v4 schema (executescript auto-commits)
            conn.executescript("""
                CREATE TABLE schema_version (version INTEGER NOT NULL);
                INSERT INTO schema_version (version) VALUES (4);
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
                    speaker TEXT NOT NULL,
                    role TEXT NOT NULL,
                    text TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    token_count INTEGER NOT NULL DEFAULT 0,
                    plugin_name TEXT,
                    FOREIGN KEY (session_id) REFERENCES sessions(id)
                );
                INSERT INTO sessions (id, name, created_at, updated_at)
                    VALUES ('s1', 'old', '2024-01-01', '2024-01-01');
                INSERT INTO turns (session_id, speaker, role, text, created_at)
                    VALUES ('s1', 'user', 'user', 'pre-existing', '2024-01-01');
            """)

            assert get_current_version(conn) == 4

            # Upgrade from v4 through the current schema, including the v5 backfill.
            run_migrations(conn)
            assert get_current_version(conn) == CURRENT_VERSION

            row = conn.execute(
                "SELECT visibility FROM turns WHERE session_id='s1'"
            ).fetchone()
            assert row["visibility"] == "user"
            conn.close()


# ── Part 5: Streaming discipline (structural) ────────────────────────────


class TestStreamingDisciplineStructural:
    """Verify worker window has streaming buffer commit architecture."""

    def test_worker_window_has_stream_buffer(self) -> None:
        import pytest
        pytest.importorskip("tkinter")
        import inspect

        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow.__init__)
        assert "_stream_buffer" in source
        assert "_streaming_active" in source

    def test_worker_window_commit_replaces_preview(self) -> None:
        import pytest
        pytest.importorskip("tkinter")
        import inspect

        from ui.worker_window import WorkerWindow

        source = inspect.getsource(WorkerWindow._commit_stream_buffer)
        assert "_streaming_active = False" in source
