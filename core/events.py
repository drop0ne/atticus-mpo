"""
core/events.py
──────────────
Session event contracts for the Worker Session architecture.

Phase 1 (D122): Passive immutable event type carrying session-id,
event type string, UTC timestamp, and a primitive-only payload dict.

Rules:
- payload must contain only serializable / primitive values
- do NOT place live objects (Tk widgets, connections, file handles) in payloads
- every meaningful state change emits a SessionEvent
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

from core.types import now_iso

# ── Event type constants ─────────────────────────────────────────────────

SESSION_STARTED: Final[str] = "SESSION_STARTED"
STATUS_CHANGED: Final[str] = "STATUS_CHANGED"
OUTPUT_CHUNK: Final[str] = "OUTPUT_CHUNK"
INSTRUCTION_RECEIVED: Final[str] = "INSTRUCTION_RECEIVED"
TURN_STARTED: Final[str] = "TURN_STARTED"
TURN_COMPLETED: Final[str] = "TURN_COMPLETED"  # D132: per-turn for incremental persistence
COMPLETED: Final[str] = "COMPLETED"
ERROR_RAISED: Final[str] = "ERROR_RAISED"


# ── SessionEvent ─────────────────────────────────────────────────────────

@dataclass(frozen=True, slots=True)
class SessionEvent:
    """Immutable event emitted by a WorkerSession.

    All payloads must be serializable primitives (str, int, float, bool,
    None, list, dict).  Never store live objects.
    """

    session_id: str
    event_type: str
    timestamp_utc: str = field(default_factory=now_iso)
    payload: dict[str, object] = field(default_factory=dict)
