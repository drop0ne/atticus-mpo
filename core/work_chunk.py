"""
core/work_chunk.py
──────────────────
Immutable work-unit descriptor for the Worker Session architecture.

Phase 1 (D122): A WorkChunk is a frozen snapshot of a bounded task
that can be assigned to a WorkerSession.  It carries enough context
for the session to execute independently without back-referencing
the parent control plane.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WorkChunk:
    """Immutable description of a single bounded work unit.

    Passed to a WorkerSession at construction time.
    All fields are primitives or tuples of primitives.
    """

    chunk_id: str
    parent_job_id: str
    title: str
    objective: str
    context: str
    acceptance_criteria: tuple[str, ...] = ()
    priority: int = 0
    tags: tuple[str, ...] = ()
