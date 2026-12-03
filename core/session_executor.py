"""
core/session_executor.py
────────────────────────
Execution contracts for the WorkerSession real-provider path.

Phase 3 (D125): Defines a minimal protocol for synchronous provider turn
execution that WorkerSession can call from its background thread.
v4.7.0 (D127): Added stop_event for deep cancellation propagation.

Rules:
- strictly headless — no Tkinter imports
- no direct provider imports — the concrete adapter lives in services/
- the on_chunk callback is optional (for streaming output)
- stop_event propagates cancellation into the active provider stream
- all fields on SessionTurnResult are primitives or tuples of primitives
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from core.types import Turn


@dataclass(frozen=True, slots=True)
class SessionTurnResult:
    """Immutable result of a single provider turn execution.

    Constructed by a SessionTurnExecutor after the provider call
    completes (or fails).  ``cancelled`` indicates the turn was
    interrupted mid-stream by stop_event.

    P0-3 (beta.1.1): ``finish_reason`` captures the provider's stop
    reason (e.g., 'stop', 'length', 'content_filter').
    ``complete`` indicates whether the turn finished naturally
    (True) or was truncated/interrupted (False).
    """

    success: bool
    text: str = ""
    output_tokens: int = 0
    input_tokens: int | None = None
    error: str = ""
    model_id: str = ""
    provider: str = ""
    cancelled: bool = False
    finish_reason: str | None = None
    complete: bool = True  # False if truncated/interrupted/length-limited
    metrics: dict[str, object] = field(default_factory=dict)


@runtime_checkable
class SessionTurnExecutor(Protocol):
    """Protocol for executing a single provider turn synchronously.

    Called by WorkerSession._run() from its background thread.
    Must be thread-safe.  Must NOT import Tkinter.

    Parameters:
        system_prompt: Compiled system prompt for this turn.
        transcript_context: Recent transcript lines for provider context.
        objective: The mission objective / user goal.
        on_chunk: Optional streaming callback — called with each text chunk
                  as it arrives from the provider.
        stop_event: Threading event that, when set, signals the executor
                    to break the active stream and return immediately.

    Returns:
        SessionTurnResult with the full response text and token counts.
    """

    def __call__(
        self,
        *,
        system_prompt: str,
        transcript_context: tuple[str, ...],
        objective: str,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult: ...


class TypedTurnExecutor(Protocol):
    """Auto adapter with its provider, prompt and resolved dispatch model frozen."""

    @property
    def dispatch_model_id(self) -> str: ...

    def execute_typed(
        self,
        *,
        history: tuple[Turn, ...],
        objective: str,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult: ...
