"""
services/orchestrator.py
─────────────────────────
Atticus orchestrator foundation.

Defines:
  TurnPolicy     — how providers take turns
  OrchestratorConfig — what governs a run
  OrchestratorState  — visible runtime state (no Tkinter dependency)

The orchestrator does NOT own threads or queues — those remain in
ConversationService. The orchestrator owns policy and state tracking
that the ConversationService and UI both observe.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from core.logging_config import get_logger
from core.trace_context import trace_fields
from core.types import ProviderName

log = get_logger("orchestrator")

# ─────────────────────────── turn policy ─────────────────────────────────────

class TurnPolicy(StrEnum):
    """How providers take turns in a run."""
    SINGLE     = "single"      # one provider only, manual sends
    BRIDGE     = "bridge"      # alternating between two providers
    CRITIQUE   = "critique"    # one drives, one critiques, repeat


TURN_POLICY_LABELS: Final[dict[TurnPolicy, str]] = {
    TurnPolicy.SINGLE:   "Single — manual sends to one provider",
    TurnPolicy.BRIDGE:   "Bridge — automatic alternation between two providers",
    TurnPolicy.CRITIQUE: "Critique loop — driver advances, critic reviews",
}

TURN_POLICY_DESCRIPTIONS: Final[dict[TurnPolicy, str]] = {
    TurnPolicy.SINGLE: (
        "The operator sends messages to one chosen provider at a time. "
        "No automatic turn-taking."
    ),
    TurnPolicy.BRIDGE: (
        "After each provider response, the orchestrator automatically sends the "
        "transcript to the next configured provider. Continues until the turn limit "
        "is reached or a [[STOP]] signal is detected."
    ),
    TurnPolicy.CRITIQUE: (
        "One provider acts as architect (advances the design), the other as critic "
        "(identifies the single highest-impact flaw). Bridge Cell Packs configure "
        "the role prompt for each provider."
    ),
}


# ─────────────────────────── run state ───────────────────────────────────────

class RunPhase(StrEnum):
    IDLE       = "idle"
    REQUESTING = "requesting"
    STREAMING  = "streaming"
    DONE       = "done"
    ERROR      = "error"
    STOPPED    = "stopped"


@dataclass(slots=True)
class OrchestratorState:
    """
    Visible runtime state for the current orchestrator run.
    All fields are safe to read from the UI thread.
    This object is owned by the ViewModel and updated via the message queue.
    """
    phase:              RunPhase        = RunPhase.IDLE
    turn_policy:        TurnPolicy      = TurnPolicy.BRIDGE
    active_provider:    ProviderName | None = None
    turns_completed:    int             = 0
    turns_max:          int             = 0
    total_tokens:       int             = 0
    last_error:         str             = ""
    stop_reason:        str             = ""
    active_cell_ids:    tuple[str, ...] = field(default_factory=tuple)
    active_pack_id:     str | None      = None

    def is_busy(self) -> bool:
        return self.phase in (RunPhase.REQUESTING, RunPhase.STREAMING)

    def status_line(self) -> str:
        """Single-line status string for display in the UI status bar."""
        if self.phase == RunPhase.IDLE:
            return "Idle"
        if self.phase == RunPhase.REQUESTING:
            provider = self.active_provider.value if self.active_provider else "?"
            return f"Requesting {provider}…"
        if self.phase == RunPhase.STREAMING:
            provider = self.active_provider.value if self.active_provider else "?"
            return f"Streaming {provider}…"
        if self.phase == RunPhase.STOPPED:
            return f"Stopped — {self.stop_reason}" if self.stop_reason else "Stopped"
        if self.phase == RunPhase.ERROR:
            return f"Error — {self.last_error}"
        if self.phase == RunPhase.DONE:
            return (
                f"Done — {self.turns_completed} turn(s), "
                f"{self.total_tokens:,} tokens"
            )
        return self.phase.value

    def reset_run(self) -> None:
        self.phase           = RunPhase.IDLE
        self.active_provider = None
        self.turns_completed = 0
        self.last_error      = ""
        self.stop_reason     = ""

    def on_turn_start(self, provider: ProviderName) -> None:
        log.debug("on_turn_start: provider=%s  %s", provider.value, trace_fields())
        self.active_provider = provider
        self.phase           = RunPhase.REQUESTING

    def on_streaming(self) -> None:
        self.phase = RunPhase.STREAMING

    def on_turn_complete(self, token_count: int) -> None:
        log.debug("on_turn_complete: turns=%d tokens=%d  %s", self.turns_completed + 1, token_count, trace_fields())
        self.turns_completed += 1
        self.total_tokens    += token_count
        self.active_provider = None
        # caller decides phase (IDLE / next turn)

    def on_stop(self, reason: str = "") -> None:
        log.info("on_stop: reason=%r  %s", reason, trace_fields())
        self.phase           = RunPhase.STOPPED
        self.active_provider = None
        self.stop_reason     = reason

    def on_error(self, error: str) -> None:
        log.info("on_error: error_len=%d  %s", len(error), trace_fields())
        self.phase           = RunPhase.ERROR
        self.active_provider = None
        self.last_error      = error


# ─────────────────────────── orchestrator config ──────────────────────────────

@dataclass(slots=True)
class OrchestratorConfig:
    """
    Operator-supplied configuration for a run.
    Derived from ProgramSettings + active memory cells + selected packs.
    """
    turn_policy:         TurnPolicy            = TurnPolicy.BRIDGE
    starter_provider:    ProviderName          = ProviderName.OPENAI
    max_turns:           int                   = 6
    active_cell_ids:     list[str]             = field(default_factory=list)
    active_pack_id:      str | None            = None
    stop_phrase:         str                   = "[[STOP]]"

    # Per-provider role labels (displayed in UI, used for logging)
    provider_roles: dict[ProviderName, str] = field(default_factory=dict)

    def role_for(self, provider: ProviderName) -> str:
        return self.provider_roles.get(provider, provider.value)
