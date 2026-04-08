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


def format_memory_cells_for_prompt(cells: list[StoredMemoryCell]) -> str:
    """Format StoredMemoryCells into a deterministic, bounded context block.

    Returns empty string if no cells exist.
    """
    if not cells:
        return ""

    bounded = cells[-MAX_INJECTED_CELLS:]  # most recent cells
    lines: list[str] = ["\n[Child Worker Findings]"]
    total_chars = 0

    for cell in bounded:
        worker = cell.source_worker_id or "unknown"
        entry = (
            f"- Source Worker: {worker} | Date: {cell.created_at}\n"
            f"  {cell.content.strip()}"
        )
        if total_chars + len(entry) > MAX_INJECTED_CHARS:
            lines.append(f"- [truncated: {len(cells) - len(lines) + 1} more cells]")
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
