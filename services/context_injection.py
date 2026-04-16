"""
services/context_injection.py
──────────────────────────────
Context injection for ATTICUS v5.0.0-beta.1.

Fetches StoredMemoryCells linked to a session and formats them
for injection into the parent's effective prompt context.

Rules:
- Does NOT mutate frozen MissionProfile or ProgramSettings.
- Returns a formatted string to be appended to the per-turn context.
- Returns empty string when no memory cells exist (preserving baseline).
- Format is stable and machine-auditable.
- Bounded: cells are capped to prevent prompt blow-up.

This module does NOT import Tkinter.
"""
from __future__ import annotations

from typing import Final

from core.logging_config import get_logger
from core.trace_context import trace_fields
from core.types import StoredMemoryCell
from persistence.sqlite_store import SqliteStore

log = get_logger("context_injection")

# Maximum number of memory cells to inject per turn (prevents prompt blow-up)
MAX_INJECTED_CELLS: Final[int] = 20

# Maximum total characters of injected content
MAX_INJECTED_CHARS: Final[int] = 8000

_SCOPE_WEIGHT: Final[dict[str, int]] = {
    "session": 40,
    "task_packet": 35,
    "branch": 30,
    "project": 20,
    "global": 10,
}


def _cell_score(cell: StoredMemoryCell) -> tuple[int, int, str]:
    """Deterministic ranking for bounded context injection.

    Relevance is approximated using:
    - explicit scope
    - number of tags present
    - recency fallback via created_at string ordering

    This avoids relying on pure recency while preserving a stable output.
    """
    scope_weight = _SCOPE_WEIGHT.get(cell.context_scope, 0)
    tag_weight = len(cell.context_tags)
    return (scope_weight, tag_weight, cell.created_at)


def _rank_cells(cells: list[StoredMemoryCell]) -> list[StoredMemoryCell]:
    return sorted(cells, key=_cell_score, reverse=True)


def format_memory_cells_for_prompt(cells: list[StoredMemoryCell]) -> str:
    """Format StoredMemoryCells into a deterministic, bounded context block.

    Returns empty string if no cells exist.
    """
    if not cells:
        return ""

    ranked = _rank_cells(cells)
    bounded = ranked[:MAX_INJECTED_CELLS]
    lines: list[str] = ["\n[Memory Context]"]
    total_chars = 0

    for idx, cell in enumerate(bounded, start=1):
        worker = cell.source_worker_id or "unknown"
        tags = ", ".join(cell.context_tags) if cell.context_tags else "none"
        baseline_parts = [p for p in (cell.baseline_app_version, cell.baseline_framework_version) if p]
        baseline = " / ".join(baseline_parts) if baseline_parts else "unknown"
        summary = cell.context_summary.strip() or "(no summary)"
        entry = (
            f"- Cell {idx}: {cell.id}\n"
            f"  Scope: {cell.context_scope} | Worker: {worker} | Date: {cell.created_at}\n"
            f"  Baseline: {baseline}\n"
            f"  Tags: {tags}\n"
            f"  Summary: {summary}\n"
            f"  Finding: {cell.content.strip()}"
        )
        if total_chars + len(entry) > MAX_INJECTED_CHARS:
            lines.append(f"- [truncated: {len(bounded) - idx + 1} more cells]")
            break
        lines.append(entry)
        total_chars += len(entry)

    return "\n".join(lines)


def fetch_and_format_context(
    store: SqliteStore,
    session_id: str,
) -> str:
    """Fetch memory cells for a session and format for prompt injection.

    Returns empty string if no cells exist (preserving baseline behavior).
    """
    cells = store.get_memory_cells(session_id)
    if not cells:
        return ""

    formatted = format_memory_cells_for_prompt(cells)
    log.debug(
        "Injecting %d memory cells for session %s (%d chars)  %s",
        len(cells), session_id, len(formatted), trace_fields(),
    )
    return formatted
