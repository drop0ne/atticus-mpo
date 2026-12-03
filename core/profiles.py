"""
core/profiles.py
────────────────
Immutable mission-profile snapshot for the Worker Session architecture.

Phase 1 (D122): MissionProfile stores only extracted primitive/snapshot
values.  It does NOT hold a live ProgramSettings reference — the parent
control plane extracts the needed values at construction time and
passes them as primitives.

This is a deliberate design constraint.  If the parent config changes
after the profile is constructed, the session continues with its
original snapshot.  This prevents cross-thread mutation hazards and
keeps the session boundary clean.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class MissionProfile:
    """Immutable execution profile for a WorkerSession.

    IMPORTANT: This must NOT store a live ProgramSettings or any mutable
    reference to parent state.  All values are extracted primitives
    or immutable collections at construction time.

    D131: autonomous mode enables multi-provider rotation without
    operator pause between turns.  provider_rotation defines the
    deterministic sequence.  max_auto_turns is the hard safety cap.
    """

    profile_id: str
    goal: str
    provider: str
    model: str
    system_prompt: str
    operator_seed_instructions: str
    interface_mode: str = "worker_minimal"
    multi_turn: bool = False
    autonomous: bool = False
    max_auto_turns: int = 25
    provider_rotation: tuple[str, ...] = ()
    plugins: tuple[str, ...] = ()
    max_spend_usd: float | None = None  # None = unlimited; enforcement in _run_real()
    max_transcript_depth: int = 0  # 0 = unlimited; >0 = sliding-window compression threshold
    limits: dict[str, object] = field(default_factory=dict)
    settings: dict[str, object] = field(default_factory=dict)
    stop_phrase: str = ""  # Standalone line terminator for acknowledged Auto runs.
