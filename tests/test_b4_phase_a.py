"""
tests/test_b4_phase_a.py
Sprint B4 Phase A -- Critical bug fix tests.
"""
from __future__ import annotations
from unittest.mock import MagicMock, patch
import pytest
from core.types import ProviderName, Speaker, Role, Turn
from services.session_turn_adapter import _context_to_turns

class TestContextHydration:
    # NOTE: _context_to_turns() is the LEGACY lossy string-parse path.
    # Callers must pass allow_lossy=True to acknowledge the speaker-
    # identity-collapse seam.  The continuity-critical manual-send path
    # uses adapt_typed() + ProviderTurnAdapter(seed_turns=) instead.
    def test_empty_context(self) -> None:
        assert _context_to_turns((), allow_lossy=True) == []

    def test_assistant_output_default(self) -> None:
        turns = _context_to_turns(("Hello from AI",), allow_lossy=True)
        assert len(turns) == 1
        assert turns[0].role == Role.ASSISTANT

    def test_user_marker_detected(self) -> None:
        turns = _context_to_turns(("[user] Hello",), allow_lossy=True)
        assert turns[0].role == Role.USER

    def test_operator_marker_detected(self) -> None:
        turns = _context_to_turns(("[operator] Do this",), allow_lossy=True)
        assert turns[0].role == Role.USER

    def test_error_marker_detected(self) -> None:
        turns = _context_to_turns(("[error] Something failed",), allow_lossy=True)
        assert turns[0].role == Role.SYSTEM

    def test_mixed_context_preserves_roles(self) -> None:
        context = ("[user] Hello", "AI response", "[user] Follow up", "Another response")
        turns = _context_to_turns(context, allow_lossy=True)
        assert len(turns) == 4
        assert turns[0].role == Role.USER
        assert turns[1].role == Role.ASSISTANT
        assert turns[2].role == Role.USER
        assert turns[3].role == Role.ASSISTANT

    def test_consecutive_assistant_turns_preserved(self) -> None:
        """Old bug: consecutive assistant turns got fake alternating roles."""
        context = ("Response 1", "Response 2", "Response 3")
        turns = _context_to_turns(context, allow_lossy=True)
        assert all(t.role == Role.ASSISTANT for t in turns)

    def test_blank_entries_skipped(self) -> None:
        turns = _context_to_turns(("", "  ", "Real text"), allow_lossy=True)
        assert len(turns) == 1


class TestStateMachineLock:
    def test_ollama_btn_in_state_lock_source(self) -> None:
        """send_ollama_btn must be in the centralized disable tuple."""
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "send_ollama_btn" in src
        # Must be in the same for-loop tuple as send_openai_btn
        idx_openai = src.index("send_openai_btn")
        idx_ollama = src.index("send_ollama_btn")
        # Both should be within 200 chars of each other (same tuple)
        assert abs(idx_openai - idx_ollama) < 300

    def test_turn_completed_does_not_set_idle(self) -> None:
        """TURN_COMPLETED must NOT trigger _set_run_state(IDLE)."""
        with open("ui/app.py", "r", encoding="utf-8") as f:
            lines = f.readlines()
        in_turn_completed = False
        for i, line in enumerate(lines):
            if "etype == TURN_COMPLETED" in line:
                in_turn_completed = True
            elif in_turn_completed and ("elif etype ==" in line or "if session.state" in line):
                in_turn_completed = False
            if in_turn_completed and "_set_run_state" in line and "IDLE" in line:
                raise AssertionError(f"TURN_COMPLETED block sets IDLE at line {i+1}")

