"""
services/state_controller.py
─────────────────────────────
Concrete controller for ProgramState lifecycle.

Responsibilities:
- Manage ProgramState (boot-singleton)
- Run-state transitions
- Session load/reload guard
- Live counter updates
- Stop/cancel state transitions
- State synchronization safe for persistence/UI refresh

Sprint: B5 — Settings / State / Catalog Consolidation
"""
from __future__ import annotations

from core.logging_config import get_logger
from core.trace_context import trace_fields
from core.types import (
    ProgramState,
    ProviderName,
    SessionInfo,
    Turn,
)

log = get_logger("state_controller")


class StateController:
    """Concrete controller — no abstract base, no registry."""

    def __init__(self) -> None:
        self._state = ProgramState()

    @property
    def state(self) -> ProgramState:
        return self._state

    # ── Session transitions ──────────────────────────────────────────

    def on_session_created(self, session: SessionInfo) -> None:
        """Reset state for a newly created session."""
        self._state.selected_session_id = session.id
        self._state.reset_for_new_session()
        self._state.status = f"New session: {session.name}"
        log.info("State: new session %s  %s", session.id, trace_fields())

    def on_session_loaded(self, session: SessionInfo, turns: list[Turn]) -> None:
        """Restore state from a loaded session."""
        self._state.selected_session_id = session.id
        fallback_tokens = sum(t.token_count for t in turns)
        self._state.total_tokens = session.total_tokens if session.total_tokens > 0 else fallback_tokens
        self._state.total_input_tokens = session.total_input_tokens
        self._state.total_output_tokens = session.total_output_tokens if session.total_output_tokens > 0 else fallback_tokens
        self._state.total_cost_usd = session.total_cost_usd
        self._state.total_tts_cost_usd = session.total_tts_cost_usd
        self._state.total_tts_input_tokens = session.total_tts_input_tokens
        self._state.bridge_stop_providers.clear()
        self._state.request_in_flight = False
        self._state.stop_requested = False
        self._state.auto_running = False
        self._state.auto_remaining = 0
        self._state.status = f"Loaded: {session.name}  ({len(turns)} turns)"
        log.info("State: loaded session %s (%d turns)  %s", session.id, len(turns), trace_fields())

    def on_transcript_cleared(self) -> None:
        """Reset counters when transcript is cleared."""
        self._state.reset_for_new_session()
        self._state.status = "Transcript cleared."

    # ── Run-state transitions ────────────────────────────────────────

    def begin_request(self, provider: ProviderName) -> None:
        """Mark the start of an API request."""
        log.debug("State: begin_request provider=%s  %s", provider.value, trace_fields())
        self._state.request_in_flight = True
        self._state.stop_requested = False
        self._state.last_provider = provider
        self._state.status = f"Requesting {provider.value}…"

    def on_stop_requested(self) -> None:
        """Mark that a stop has been requested."""
        self._state.on_stop_requested()

    def on_error(self, provider: ProviderName, error: str) -> None:
        """Handle a provider error."""
        log.info("State: on_error provider=%s error_len=%d  %s", provider.value, len(error), trace_fields())
        self._state.request_in_flight = False
        self._state.auto_running = False
        self._state.auto_remaining = 0
        self._state.stop_requested = False
        self._state.status = f"{provider.value} error: {error}"

    def mark_idle(self) -> None:
        """Clear request-in-flight state."""
        log.debug("State: mark_idle  %s", trace_fields())
        self._state.mark_idle()

    # ── Counter updates ──────────────────────────────────────────────

    def add_tokens(self, count: int) -> None:
        """Increment total token counter."""
        self._state.total_tokens += count

    def add_input_tokens(self, count: int) -> None:
        self._state.total_input_tokens += count

    def add_output_tokens(self, count: int) -> None:
        self._state.total_output_tokens += count

    def add_cost(self, usd: float) -> None:
        self._state.total_cost_usd += usd

    def add_tts_cost(self, usd: float, input_tokens: int) -> None:
        self._state.total_tts_cost_usd += usd
        self._state.total_tts_input_tokens += input_tokens

    # ── Bridge auto-mode ─────────────────────────────────────────────

    def start_auto_bridge(self, turns: int) -> None:
        """Start autonomous bridge mode."""
        self._state.auto_running = True
        self._state.auto_remaining = max(1, turns)
        self._state.bridge_stop_providers.clear()

    def decrement_auto_remaining(self) -> None:
        """Decrement remaining auto turns."""
        if self._state.auto_remaining > 0:
            self._state.auto_remaining -= 1

    def halt_auto(self) -> None:
        """Stop auto-bridge mode."""
        self._state.auto_running = False
        self._state.auto_remaining = 0

    # ── Status ───────────────────────────────────────────────────────

    def set_status(self, text: str) -> None:
        self._state.status = text
