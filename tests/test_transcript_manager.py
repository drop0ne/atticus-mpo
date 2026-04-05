"""
tests/test_transcript_manager.py
────────────────────────────────
Unit tests for services/transcript_manager.py (UI-TRANSCRIPT-HANDOFF-001).
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from core.types import ProviderName, Role, Speaker, Turn
from services.transcript_manager import PendingTurn, TranscriptManager


def _make_turn(
    speaker: Speaker = Speaker.OPENAI,
    text: str = "hello",
    token_count: int = 5,
) -> Turn:
    return Turn(
        speaker=speaker,
        role=Role.ASSISTANT,
        text=text,
        token_count=token_count,
    )


def _make_svc(committed: list[Turn] | None = None) -> MagicMock:
    svc = MagicMock()
    svc.get_transcript.return_value = list(committed or [])
    svc.finalize_stream_turn.return_value = _make_turn()
    return svc


# ── PendingTurn ──────────────────────────────────────────────────────


class TestPendingTurn:
    def test_empty_text(self) -> None:
        pt = PendingTurn(provider=ProviderName.OPENAI)
        assert pt.text == ""

    def test_text_joins_chunks(self) -> None:
        pt = PendingTurn(provider=ProviderName.ANTHROPIC, chunks=["Hello", " world"])
        assert pt.text == "Hello world"

    def test_as_turn_uses_correct_speaker(self) -> None:
        pt = PendingTurn(provider=ProviderName.GEMINI, chunks=["test"])
        turn = pt.as_turn()
        assert turn.speaker == Speaker.GEMINI
        assert turn.role == Role.ASSISTANT
        assert turn.text == "test"
        assert turn.token_count == 0
        assert turn.visibility == "user"

    def test_as_turn_openai(self) -> None:
        pt = PendingTurn(provider=ProviderName.OPENAI, chunks=["hi"])
        assert pt.as_turn().speaker == Speaker.OPENAI

    def test_as_turn_anthropic(self) -> None:
        pt = PendingTurn(provider=ProviderName.ANTHROPIC, chunks=["hi"])
        assert pt.as_turn().speaker == Speaker.ANTHROPIC


# ── TranscriptManager basics ────────────────────────────────────────


class TestTranscriptManagerBasics:
    def test_initial_state_not_streaming(self) -> None:
        mgr = TranscriptManager(_make_svc())
        assert mgr.is_streaming is False
        assert mgr.active_provider is None

    def test_begin_stream_sets_streaming(self) -> None:
        mgr = TranscriptManager(_make_svc())
        mgr.begin_stream(ProviderName.OPENAI)
        assert mgr.is_streaming is True
        assert mgr.active_provider == ProviderName.OPENAI

    def test_cancel_clears_streaming(self) -> None:
        mgr = TranscriptManager(_make_svc())
        mgr.begin_stream(ProviderName.OPENAI)
        mgr.cancel_stream()
        assert mgr.is_streaming is False
        assert mgr.active_provider is None

    def test_cancel_when_not_streaming_is_safe(self) -> None:
        mgr = TranscriptManager(_make_svc())
        mgr.cancel_stream()
        assert mgr.is_streaming is False


# ── get_renderable_turns ─────────────────────────────────────────────


class TestGetRenderableTurns:
    def test_committed_only(self) -> None:
        t1 = _make_turn(text="committed")
        mgr = TranscriptManager(_make_svc([t1]))
        turns = mgr.get_renderable_turns()
        assert len(turns) == 1
        assert turns[0].text == "committed"

    def test_committed_plus_pending(self) -> None:
        t1 = _make_turn(text="committed")
        mgr = TranscriptManager(_make_svc([t1]))
        mgr.begin_stream(ProviderName.GEMINI)
        mgr.append_chunk("live ")
        mgr.append_chunk("chunk")
        turns = mgr.get_renderable_turns()
        assert len(turns) == 2
        assert turns[0].text == "committed"
        assert turns[1].text == "live chunk"
        assert turns[1].speaker == Speaker.GEMINI

    def test_no_pending_after_cancel(self) -> None:
        t1 = _make_turn(text="committed")
        mgr = TranscriptManager(_make_svc([t1]))
        mgr.begin_stream(ProviderName.OPENAI)
        mgr.append_chunk("partial")
        mgr.cancel_stream()
        turns = mgr.get_renderable_turns()
        assert len(turns) == 1

    def test_empty_transcript_no_streaming(self) -> None:
        mgr = TranscriptManager(_make_svc([]))
        assert mgr.get_renderable_turns() == []


# ── append_chunk ─────────────────────────────────────────────────────


class TestAppendChunk:
    def test_chunks_accumulate(self) -> None:
        mgr = TranscriptManager(_make_svc())
        mgr.begin_stream(ProviderName.ANTHROPIC)
        mgr.append_chunk("a")
        mgr.append_chunk("b")
        mgr.append_chunk("c")
        turns = mgr.get_renderable_turns()
        assert turns[-1].text == "abc"

    def test_append_without_stream_is_noop(self) -> None:
        mgr = TranscriptManager(_make_svc())
        mgr.append_chunk("orphan")
        assert mgr.is_streaming is False
        assert mgr.get_renderable_turns() == []


# ── finalize_stream ──────────────────────────────────────────────────


class TestFinalizeStream:
    def test_finalize_calls_service(self) -> None:
        svc = _make_svc()
        mgr = TranscriptManager(svc)
        mgr.begin_stream(ProviderName.OPENAI)
        mgr.append_chunk("hello")
        mgr.finalize_stream(10)
        svc.finalize_stream_turn.assert_called_once_with(
            ProviderName.OPENAI, "hello", 10,
        )

    def test_finalize_clears_pending(self) -> None:
        mgr = TranscriptManager(_make_svc())
        mgr.begin_stream(ProviderName.OPENAI)
        mgr.append_chunk("text")
        mgr.finalize_stream(5)
        assert mgr.is_streaming is False
        assert mgr.active_provider is None

    def test_finalize_without_pending_raises(self) -> None:
        mgr = TranscriptManager(_make_svc())
        with pytest.raises(RuntimeError, match="no pending turn"):
            mgr.finalize_stream(5)


# ── Handoff boundary: begin_stream while pending ─────────────────────


class TestHandoffBoundary:
    def test_begin_stream_discards_prior_pending(self) -> None:
        mgr = TranscriptManager(_make_svc())
        mgr.begin_stream(ProviderName.OPENAI)
        mgr.append_chunk("old data")
        # Model handoff — new provider starts without explicit finalize.
        mgr.begin_stream(ProviderName.GEMINI)
        assert mgr.active_provider == ProviderName.GEMINI
        turns = mgr.get_renderable_turns()
        assert len(turns) == 1
        assert turns[0].text == ""  # Fresh pending turn, no old data.

    def test_sequential_streams_are_independent(self) -> None:
        svc = _make_svc()
        mgr = TranscriptManager(svc)

        mgr.begin_stream(ProviderName.OPENAI)
        mgr.append_chunk("first")
        mgr.finalize_stream(5)

        mgr.begin_stream(ProviderName.ANTHROPIC)
        mgr.append_chunk("second")
        mgr.finalize_stream(8)

        assert svc.finalize_stream_turn.call_count == 2
        calls = svc.finalize_stream_turn.call_args_list
        assert calls[0].args == (ProviderName.OPENAI, "first", 5)
        assert calls[1].args == (ProviderName.ANTHROPIC, "second", 8)


# ── Error recovery ───────────────────────────────────────────────────


class TestErrorRecovery:
    def test_cancel_then_new_stream(self) -> None:
        mgr = TranscriptManager(_make_svc())
        mgr.begin_stream(ProviderName.OPENAI)
        mgr.append_chunk("partial")
        mgr.cancel_stream()
        mgr.begin_stream(ProviderName.GEMINI)
        mgr.append_chunk("fresh")
        turns = mgr.get_renderable_turns()
        assert len(turns) == 1
        assert turns[0].text == "fresh"
        assert turns[0].speaker == Speaker.GEMINI
