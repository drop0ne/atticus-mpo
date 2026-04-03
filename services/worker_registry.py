"""
services/worker_registry.py
────────────────────────────
Registry for active headless WorkerSession instances.

v5.0.0-alpha.4: Tracks child workers by session_id.  The parent
control plane or WorkerFactory registers workers here; consumers
(UI, monitoring, budget enforcement) look them up.

Thread safety: all operations are guarded by a threading.Lock
since workers run on background daemon threads.
"""
from __future__ import annotations

import threading

from core.logging_config import get_logger
from core.session import WorkerSession
from core.trace_context import trace_fields

log = get_logger("worker_registry")


class WorkerRegistry:
    """Thread-safe registry of active WorkerSession instances."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._workers: dict[str, WorkerSession] = {}

    def register(self, session: WorkerSession) -> None:
        """Register a WorkerSession by its session_id."""
        with self._lock:
            self._workers[session.session_id] = session
        log.info(
            "Registered worker %s (state=%s)  %s",
            session.session_id, session.state.value, trace_fields(),
        )

    def get(self, session_id: str) -> WorkerSession | None:
        """Retrieve a registered WorkerSession, or None if not found."""
        with self._lock:
            return self._workers.get(session_id)

    def deregister(self, session_id: str) -> WorkerSession | None:
        """Remove and return a WorkerSession from the registry."""
        with self._lock:
            session = self._workers.pop(session_id, None)
        if session is not None:
            log.info(
                "Deregistered worker %s (state=%s)  %s",
                session_id, session.state.value, trace_fields(),
            )
        return session

    def active_ids(self) -> list[str]:
        """Return a snapshot of all registered session IDs."""
        with self._lock:
            return list(self._workers.keys())

    def active_count(self) -> int:
        """Return the count of registered workers."""
        with self._lock:
            return len(self._workers)

    def all_workers(self) -> list[WorkerSession]:
        """Return a snapshot list of all registered workers."""
        with self._lock:
            return list(self._workers.values())
