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


# ── A1.5: Sprint A1 regression tests ────────────────────────────────


class TestPendingTextProperty:
    """A1.4: Verify the pending_text property used by partial-stop retention."""

    def test_no_pending_returns_empty(self) -> None:
        mgr = TranscriptManager(_make_svc())
        assert mgr.pending_text == ""

    def test_pending_returns_accumulated_text(self) -> None:
        mgr = TranscriptManager(_make_svc())
        mgr.begin_stream(ProviderName.OPENAI)
        mgr.append_chunk("hello ")
        mgr.append_chunk("world")
        assert mgr.pending_text == "hello world"

    def test_pending_text_clears_after_cancel(self) -> None:
        mgr = TranscriptManager(_make_svc())
        mgr.begin_stream(ProviderName.OPENAI)
        mgr.append_chunk("data")
        mgr.cancel_stream()
        assert mgr.pending_text == ""

    def test_pending_text_clears_after_finalize(self) -> None:
        mgr = TranscriptManager(_make_svc())
        mgr.begin_stream(ProviderName.OPENAI)
        mgr.append_chunk("data")
        mgr.finalize_stream(5)
        assert mgr.pending_text == ""


class TestRepeatedChunkSingleHeader:
    """A1.5: Repeated chunk arrival produces exactly one pending turn."""

    def test_three_chunks_one_pending_turn(self) -> None:
        t1 = _make_turn(text="committed")
        mgr = TranscriptManager(_make_svc([t1]))
        mgr.begin_stream(ProviderName.ANTHROPIC)
        mgr.append_chunk("chunk1 ")
        mgr.append_chunk("chunk2 ")
        mgr.append_chunk("chunk3")
        turns = mgr.get_renderable_turns()
        # Exactly 1 committed + 1 pending = 2 total
        assert len(turns) == 2
        assert turns[1].text == "chunk1 chunk2 chunk3"
        assert turns[1].speaker == Speaker.ANTHROPIC

    def test_many_chunks_still_one_pending(self) -> None:
        mgr = TranscriptManager(_make_svc())
        mgr.begin_stream(ProviderName.GEMINI)
        for i in range(10):
            mgr.append_chunk(f"c{i} ")
        turns = mgr.get_renderable_turns()
        assert len(turns) == 1  # Only the one pending turn
        assert turns[0].text.startswith("c0 c1 c2")


class TestPartialStopRetention:
    """A1.5: Partial-stop commit preserves received text."""

    def test_partial_stop_finalizes_non_empty(self) -> None:
        """Simulates A1.4 retention: non-empty pending -> finalize(0)."""
        svc = _make_svc()
        mgr = TranscriptManager(svc)
        mgr.begin_stream(ProviderName.OPENAI)
        mgr.append_chunk("partial ")
        mgr.append_chunk("output")

        # A1.4 retention logic: check and finalize
        assert mgr.is_streaming
        assert mgr.pending_text.strip()
        mgr.finalize_stream(token_count=0)

        svc.finalize_stream_turn.assert_called_once_with(
            ProviderName.OPENAI, "partial output", 0,
        )
        assert not mgr.is_streaming

    def test_partial_stop_single_chunk_preserved(self) -> None:
        """Even a single chunk is preserved on partial stop."""
        svc = _make_svc()
        mgr = TranscriptManager(svc)
        mgr.begin_stream(ProviderName.ANTHROPIC)
        mgr.append_chunk("only one chunk")

        assert mgr.pending_text.strip()
        mgr.finalize_stream(token_count=0)

        svc.finalize_stream_turn.assert_called_once_with(
            ProviderName.ANTHROPIC, "only one chunk", 0,
        )


class TestEmptyStopDiscard:
    """A1.5: Stop before first chunk creates no empty assistant turn."""

    def test_stop_before_any_chunk_no_commit(self) -> None:
        """A1.4 logic: empty pending -> cancel, no finalize."""
        svc = _make_svc()
        mgr = TranscriptManager(svc)
        mgr.begin_stream(ProviderName.OPENAI)
        # No chunks appended — immediate stop

        assert mgr.is_streaming
        assert not mgr.pending_text.strip()
        mgr.cancel_stream()

        svc.finalize_stream_turn.assert_not_called()
        assert not mgr.is_streaming

    def test_stop_with_whitespace_only_no_commit(self) -> None:
        """Whitespace-only pending is treated as empty."""
        svc = _make_svc()
        mgr = TranscriptManager(svc)
        mgr.begin_stream(ProviderName.GEMINI)
        mgr.append_chunk("   ")
        mgr.append_chunk("\n")

        assert mgr.is_streaming
        assert not mgr.pending_text.strip()
        mgr.cancel_stream()

        svc.finalize_stream_turn.assert_not_called()
