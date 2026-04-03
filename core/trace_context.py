"""
core/trace_context.py
─────────────────────
Thread-local correlation context for end-to-end traceability.

Every critical operation in Atticus carries a TraceContext with:
  - correlation_id: unique per top-level action (UI click, scheduled task)
  - session_id: active conversation session
  - worker_id: WorkerSession ID when applicable

Usage:
    from core.trace_context import current_trace, bind_trace, trace_fields

    # At action entry point (UI handler, worker start):
    with bind_trace(session_id="abc", worker_id="w1"):
        log.info("doing work", extra=trace_fields())

    # Read current context anywhere in the call stack:
    ctx = current_trace()
"""
from __future__ import annotations

import contextvars
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class TraceContext:
    """Immutable correlation context carried through a single action."""

    correlation_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    session_id: str | None = None
    worker_id: str | None = None
    actor: str = "system"

    def as_dict(self) -> dict[str, str | None]:
        return {
            "correlation_id": self.correlation_id,
            "session_id": self.session_id,
            "worker_id": self.worker_id,
            "actor": self.actor,
        }


_TRACE_VAR: contextvars.ContextVar[TraceContext | None] = contextvars.ContextVar(
    "atticus_trace", default=None
)

_DEFAULT_TRACE = TraceContext()


def current_trace() -> TraceContext:
    """Return the current thread/task trace context."""
    return _TRACE_VAR.get() or _DEFAULT_TRACE


def trace_fields() -> dict[str, str | None]:
    """Return the current trace context as a dict suitable for log extra= or audit records."""
    return current_trace().as_dict()


@contextmanager
def bind_trace(
    *,
    session_id: str | None = None,
    worker_id: str | None = None,
    actor: str = "system",
    correlation_id: str | None = None,
) -> Iterator[TraceContext]:
    """Bind a new TraceContext for the duration of a with-block.

    Restores the previous context on exit.  If correlation_id is not
    provided, a fresh one is generated.
    """
    ctx = TraceContext(
        correlation_id=correlation_id or uuid.uuid4().hex[:12],
        session_id=session_id,
        worker_id=worker_id,
        actor=actor,
    )
    token = _TRACE_VAR.set(ctx)
    try:
        yield ctx
    finally:
        _TRACE_VAR.reset(token)


def set_trace(ctx: TraceContext) -> contextvars.Token[TraceContext | None]:
    """Set trace context directly (for thread boundaries). Returns reset token."""
    return _TRACE_VAR.set(ctx)


def reset_trace(token: contextvars.Token[TraceContext | None]) -> None:
    """Reset trace context to a previous value."""
    _TRACE_VAR.reset(token)
