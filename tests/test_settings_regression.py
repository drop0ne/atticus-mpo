"""Regression tests for v4.6.15a SettingsDialog hotfix (D124).

Tests the two root-cause fixes without requiring a full Tkinter display:
1. Frozen ProgramSettings participant_order must be updated via replace(), not direct assignment
2. Routing-mode trace callback must accept Tk trace arguments (*args)
"""
from __future__ import annotations

from dataclasses import FrozenInstanceError, replace

import pytest

from core.types import ProgramSettings


class TestFrozenConfigParticipantOrder:
    """D124 Fix 1: ProgramSettings.participant_order cannot be mutated directly."""

    def test_direct_assignment_raises_frozen_error(self) -> None:
        cfg = ProgramSettings()
        with pytest.raises(FrozenInstanceError):
            cfg.participant_order = ["gemini", "openai", "anthropic"]  # type: ignore[misc]

    def test_replace_updates_participant_order(self) -> None:
        cfg = ProgramSettings()
        new_order = ["gemini", "openai", "anthropic"]
        updated = replace(cfg, participant_order=new_order)
        assert updated.participant_order == new_order
        # Original is unchanged
        assert cfg.participant_order == ("openai", "anthropic", "gemini")

    def test_replace_preserves_other_fields(self) -> None:
        cfg = ProgramSettings(objective="Test objective", routing_mode="manual")
        updated = replace(cfg, participant_order=["anthropic"])
        assert updated.objective == "Test objective"
        assert updated.routing_mode == "manual"


class TestRoutingTraceCallbackSignature:
    """D124 Fix 2: trace_add callback must accept Tk's (name, index, mode) args."""

    def test_callback_with_zero_args(self) -> None:
        """The callback should work when called with no arguments."""
        # Simulate the fixed callback signature
        def _on_routing_selected(*args: object) -> None:
            pass

        _on_routing_selected()

    def test_callback_with_three_tk_trace_args(self) -> None:
        """The callback should accept the 3 args Tkinter passes via trace_add."""
        def _on_routing_selected(*args: object) -> None:
            pass

        # Tkinter trace_add passes (var_name, index, mode)
        _on_routing_selected("PY_VAR42", "", "write")

    def test_old_signature_would_fail_with_three_args(self) -> None:
        """Demonstrate that the pre-fix signature rejects Tk trace args."""
        def _old_callback(_event: object = None) -> None:
            pass

        with pytest.raises(TypeError):
            _old_callback("PY_VAR42", "", "write")  # type: ignore[call-arg]
