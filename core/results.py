"""
core/results.py
───────────────
Immutable mission-result snapshot for the Worker Session architecture.

Phase 1 (D122): MissionResult is the terminal output of a WorkerSession.
It is constructed once when the session reaches a terminal state
(COMPLETED, DISCARDED, FAILED) and must not be mutated by callers.

All fields are primitives or tuples of primitives.  This is a snapshot,
not a live view — the session is done when this object exists.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class MissionResult:
    """Immutable terminal result of a WorkerSession execution.

    Constructed once on session completion.  Callers must not
    attempt to mutate the returned result.
    """

    session_id: str
    chunk_id: str
    goal: str
    final_state: str
    success: bool
    discarded: bool
    transcript: tuple[str, ...] = ()
    report: str = ""
    errors: tuple[str, ...] = ()
    metrics: dict[str, object] = field(default_factory=dict)
    artifacts: tuple[str, ...] = ()
