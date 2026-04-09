"""
tests/test_stream_epoch.py

Regression tests for the stream-epoch counter that prevents transcript
duplication from stale renders and double-commits.

Root cause: the TURN_COMPLETED handler's else-branch could commit a turn
via finalize_stream_turn when the stream had already been finalized by
another handler in the same poll cycle, causing the turn to appear twice.
"""
from __future__ import annotations

from unittest.mock import MagicMock

from core.types import ProviderName, Turn
from services.transcript_manager import TranscriptManager


def _make_mgr() -> tuple[TranscriptManager, MagicMock]:
    svc = MagicMock()
    svc.get_transcript.return_value = []
    svc.finalize_stream_turn.return_value = Turn(
        speaker=ProviderName.OPENAI,
        role="assistant",
        text="hello",
        token_count=5,
    )
    mgr = TranscriptManager(svc)
    return mgr, svc


# ── 1. Epoch counter lifecycle ─────────────────────────────────────────


class TestStreamEpochLifecycle:
    def test_initial_epoch_is_zero(self) -> None:
        mgr, _ = _make_mgr()
        assert mgr.stream_epoch == 0

    def test_begin_stream_increments_epoch(self) -> None:
        mgr, _ = _make_mgr()
        mgr.begin_stream(ProviderName.OPENAI)
        assert mgr.stream_epoch == 1

    def test_finalize_stream_increments_epoch(self) -> None:
        mgr, _ = _make_mgr()
        mgr.begin_stream(ProviderName.OPENAI)
        mgr.append_chunk("hello")
        mgr.finalize_stream(5)
        assert mgr.stream_epoch == 2

    def test_cancel_stream_increments_epoch(self) -> None:
        mgr, _ = _make_mgr()
        mgr.begin_stream(ProviderName.OPENAI)
        mgr.cancel_stream()
        assert mgr.stream_epoch == 2

    def test_epoch_monotonically_increases(self) -> None:
        mgr, _ = _make_mgr()
        epochs = [mgr.stream_epoch]
        mgr.begin_stream(ProviderName.OPENAI)
        epochs.append(mgr.stream_epoch)
        mgr.append_chunk("hello")
        mgr.finalize_stream(5)
        epochs.append(mgr.stream_epoch)
        mgr.begin_stream(ProviderName.ANTHROPIC)
        epochs.append(mgr.stream_epoch)
        mgr.cancel_stream()
        epochs.append(mgr.stream_epoch)
        assert epochs == [0, 1, 2, 3, 4]

    def test_cancel_without_pending_still_increments(self) -> None:
        mgr, _ = _make_mgr()
        mgr.cancel_stream()
        assert mgr.stream_epoch == 1


# ── 2. Epoch-based double-commit prevention ────────────────────────────


class TestDoubleCommitPrevention:
    """Simulate the race: finalize called by one handler, TURN_COMPLETED
    else-branch should detect epoch change and skip the commit."""

    def test_epoch_changes_after_finalize(self) -> None:
        mgr, _svc = _make_mgr()
        mgr.begin_stream(ProviderName.OPENAI)
        epoch_before = mgr.stream_epoch  # 1

        mgr.append_chunk("hello")
        mgr.finalize_stream(5)

        epoch_after = mgr.stream_epoch  # 2
        assert epoch_after != epoch_before
        assert not mgr.is_streaming

    def test_else_branch_skips_when_epoch_changed(self) -> None:
        """Simulates the TURN_COMPLETED handler logic with epoch guard."""
        mgr, svc = _make_mgr()
        mgr.begin_stream(ProviderName.OPENAI)
        epoch_at_poll_start = mgr.stream_epoch  # 1

        # Simulate: another handler finalized the stream
        mgr.append_chunk("hello")
        mgr.finalize_stream(5)
        svc.finalize_stream_turn.reset_mock()

        # Now TURN_COMPLETED handler runs:
        epoch_now = mgr.stream_epoch  # 2
        if mgr.is_streaming:
            mgr.finalize_stream(5)
        elif epoch_now == epoch_at_poll_start:
            svc.finalize_stream_turn(ProviderName.OPENAI, "hello", 5)
        else:
            pass  # Skip — double commit prevented

        # finalize_stream_turn should NOT have been called again
        svc.finalize_stream_turn.assert_not_called()

    def test_else_branch_commits_when_epoch_unchanged(self) -> None:
        """Non-streaming turn: epoch unchanged, direct commit is safe."""
        mgr, svc = _make_mgr()
        epoch_at_poll_start = mgr.stream_epoch  # 0

        # TURN_COMPLETED for a non-streaming turn:
        epoch_now = mgr.stream_epoch  # 0
        if mgr.is_streaming:
            mgr.finalize_stream(5)
        elif epoch_now == epoch_at_poll_start:
            svc.finalize_stream_turn(ProviderName.OPENAI, "hello", 5)

        svc.finalize_stream_turn.assert_called_once()


# ── 3. Source-level regression ─────────────────────────────────────────


class TestSourceLevelGuards:
    def test_epoch_guard_in_poll_active_session(self) -> None:
        """_poll_active_session must capture epoch snapshot."""
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert "_epoch_at_poll_start" in src
        assert "stream_epoch" in src

    def test_epoch_guard_in_render_active_tail(self) -> None:
        """_render_active_tail must check epoch validity."""
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert "stream_epoch != epoch" in src

    def test_transcript_manager_has_epoch(self) -> None:
        with open("services/transcript_manager.py", encoding="utf-8") as f:
            src = f.read()
        assert "_stream_epoch" in src
        assert "stream_epoch" in src
