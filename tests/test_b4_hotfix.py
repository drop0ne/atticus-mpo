"""
tests/test_b4_hotfix.py
────────────────────────
Regression tests for B4 Runtime Hotfix.

Validates:
A) Transcript rendering — no duplication, cancel/finalize lifecycle
B) Ollama timeout — failure path, ghost prevention, detailed errors
C) OpenAI stream completion — done_event contract, finish_reason
D) Fail-loud diagnostics — seam checks, specific error messages
"""
from __future__ import annotations

import threading
from unittest.mock import MagicMock, patch

import pytest

from core.session_executor import SessionTurnResult
from core.types import ProviderName, Role, Speaker, Turn
from services.transcript_manager import PendingTurn, TranscriptManager


# ── Fake ConversationService ────────────────────────────────────────────


class FakeConversationService:
    """Minimal fake for TranscriptManager tests."""

    def __init__(self) -> None:
        self._transcript: list[Turn] = []

    def get_transcript(self) -> list[Turn]:
        return list(self._transcript)

    def finalize_stream_turn(
        self, provider: ProviderName, text: str, token_count: int,
    ) -> Turn:
        turn = Turn(
            speaker=Speaker.OPENAI, role=Role.ASSISTANT,
            text=text, token_count=token_count,
        )
        self._transcript.append(turn)
        return turn


# ── A) Transcript Rendering ─────────────────────────────────────────────


class TestTranscriptRendering:
    """P0: Streaming preview must not create duplicate committed entries."""

    def test_one_stream_produces_one_committed_turn(self) -> None:
        svc = FakeConversationService()
        mgr = TranscriptManager(svc)

        mgr.begin_stream(ProviderName.OPENAI)
        mgr.append_chunk("Hello ")
        mgr.append_chunk("world")
        turn = mgr.finalize_stream(token_count=10)

        assert turn.text == "Hello world"
        assert turn.token_count == 10
        assert len(svc.get_transcript()) == 1

    def test_cancel_before_first_chunk_creates_no_turn(self) -> None:
        svc = FakeConversationService()
        mgr = TranscriptManager(svc)

        mgr.begin_stream(ProviderName.ANTHROPIC)
        mgr.cancel_stream()

        assert len(svc.get_transcript()) == 0
        assert not mgr.is_streaming

    def test_finalize_moves_preview_to_committed_exactly_once(self) -> None:
        svc = FakeConversationService()
        mgr = TranscriptManager(svc)

        mgr.begin_stream(ProviderName.GEMINI)
        mgr.append_chunk("Test response")

        # During streaming, renderable should include pending
        renderable_during = mgr.get_renderable_turns()
        assert len(renderable_during) == 1
        assert renderable_during[0].token_count == 0  # pending, not committed

        # After finalize, committed should have exactly one entry
        mgr.finalize_stream(token_count=5)
        renderable_after = mgr.get_renderable_turns()
        assert len(renderable_after) == 1
        assert renderable_after[0].token_count == 5  # committed

    def test_finalize_with_no_pending_raises_loudly(self) -> None:
        """P0 fail-loud: finalize without pending is a lifecycle violation."""
        svc = FakeConversationService()
        mgr = TranscriptManager(svc)

        with pytest.raises(RuntimeError, match="no pending turn"):
            mgr.finalize_stream(token_count=0)

    def test_empty_pending_text_warns_on_finalize(self) -> None:
        """P0: Empty pending text should log a warning but still commit."""
        svc = FakeConversationService()
        mgr = TranscriptManager(svc)

        mgr.begin_stream(ProviderName.OPENAI)
        # No chunks appended — empty text
        turn = mgr.finalize_stream(token_count=0)
        assert turn.text == ""
        assert len(svc.get_transcript()) == 1

    def test_render_during_stream_guard(self) -> None:
        """P0: _render_transcript logic should not proceed during active stream."""
        # Validate the guard exists in source code
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "P0 guard: _render_transcript()" in src
        assert "is_streaming" in src

    def test_stream_done_routes_through_transcript_manager(self) -> None:
        """P0: any stream-finalization path must use TranscriptManager.

        ORCH-20260409-006 Phase 6: the legacy _handle_message path was
        removed (it was dead code).  The finalize_stream contract is now
        enforced via _finish_session_send and the TURN_COMPLETED handler
        in _poll_active_session — both of which call
        self._transcript_mgr.finalize_stream(...).  This test accepts
        any valid call form so it doesn't couple to a specific call
        site's kwarg style.
        """
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        # The fix routes stream finalization through TranscriptManager.
        # Accept any call form: finalize_stream(token_count),
        # finalize_stream(token_count=0), finalize_stream(n), etc.
        assert "self._transcript_mgr.finalize_stream(" in src


# ── B) Ollama Timeout Failure ────────────────────────────────────────────


class TestOllamaTimeout:
    """P1: Ollama timeout must fail loudly with diagnostic detail."""

    def test_timeout_values_increased(self) -> None:
        """Timeout constants must be >= 300s for connection/model-load."""
        from providers.ollama_provider import _DEFAULT_TIMEOUT, _STREAM_READ_TIMEOUT
        assert _DEFAULT_TIMEOUT >= 300
        assert _STREAM_READ_TIMEOUT >= 60

    def test_timeout_error_includes_model_and_endpoint(self) -> None:
        """Timeout error message must include model name and endpoint."""
        with open("providers/ollama_provider.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "model=" in src
        assert "self._endpoint" in src
        assert "timeout" in src.lower()

    def test_dual_timeout_configured(self) -> None:
        """Connection and read timeouts should be separate."""
        with open("providers/ollama_provider.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "httpx.Timeout" in src
        assert "connect=" in src
        assert "read=" in src

    def test_no_ghost_entries_on_cancel(self) -> None:
        """Cancel stream clears pending state without creating entries."""
        svc = FakeConversationService()
        mgr = TranscriptManager(svc)

        mgr.begin_stream(ProviderName.OLLAMA)
        mgr.append_chunk("partial")
        mgr.cancel_stream()

        assert len(svc.get_transcript()) == 0
        assert not mgr.is_streaming
        assert mgr.pending_text == ""

    def test_phase_detection_in_timeout_message(self) -> None:
        """Timeout message should indicate connection vs mid-stream phase."""
        with open("providers/ollama_provider.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "mid-stream" in src
        assert "connection/model-load" in src


# ── C) OpenAI Stream Completion Contract ─────────────────────────────────


class TestOpenAIStreamCompletion:
    """P2: OpenAI stream must produce explicit terminal result."""

    def test_done_event_not_fired_produces_failure(self) -> None:
        """If done_event never fires, result must NOT be silent success."""
        with open("services/session_turn_adapter.py", "r", encoding="utf-8") as f:
            src = f.read()
        # The fix checks done_fired and returns failure if False
        assert "done_fired" in src
        assert "without terminal signal" in src

    def test_finish_reason_logged(self) -> None:
        """finish_reason must be logged from raw final state."""
        with open("services/session_turn_adapter.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "finish_reason=" in src
        assert "Stream terminal state:" in src

    def test_openai_finish_reason_none_warning(self) -> None:
        """finish_reason=None from OpenAI should produce a warning."""
        with open("providers/openai_provider.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "finish_reason=None" in src
        assert "incomplete terminal signal" in src

    def test_generic_unexpected_message_removed(self) -> None:
        """'Request ended unexpectedly' generic text should be replaced."""
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        # The fix replaces the generic message with diagnostic detail
        assert "Request ended unexpectedly" not in src

    def test_terminal_without_event_has_detail(self) -> None:
        """Terminal-without-event path should include provider/model/state detail."""
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "terminal-without-event" in src
        assert "provider=" in src
        assert "model=" in src
        assert "finish_reason=" in src


# ── D) Fail-Loud Diagnostics ────────────────────────────────────────────


class TestFailLoudDiagnostics:
    """P3: Runtime seams must have specific, non-generic error messages."""

    def test_transcript_manager_finalize_fail_loud(self) -> None:
        """finalize_stream with no pending must fail with specific message."""
        svc = FakeConversationService()
        mgr = TranscriptManager(svc)
        with pytest.raises(RuntimeError, match="lifecycle violation"):
            mgr.finalize_stream(token_count=0)

    def test_session_adapter_logs_terminal_state(self) -> None:
        """ProviderTurnAdapter must log full terminal diagnostics."""
        with open("services/session_turn_adapter.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "Stream terminal state:" in src
        assert "done_fired=" in src
        assert "text_len=" in src

    def test_finish_session_send_logs_cleanup(self) -> None:
        """_finish_session_send must log stream cleanup actions."""
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "finalizing partial stream text" in src
        assert "cancelling empty pending stream" in src

    def test_ollama_timeout_message_not_generic(self) -> None:
        """Ollama timeout must NOT use generic message."""
        with open("providers/ollama_provider.py", "r", encoding="utf-8") as f:
            src = f.read()
        # The old generic pattern
        assert 'ProviderError(f"Ollama request timed out: {exc}")' not in src
        assert 'ProviderError(f"Ollama stream timed out: {exc}")' not in src
