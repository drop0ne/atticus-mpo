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

import re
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

_WORD_RE: Final[re.Pattern[str]] = re.compile(r"[a-zA-Z0-9_\-]{3,}")


def _tokenize(text: str) -> set[str]:
    return {m.group(0).lower() for m in _WORD_RE.finditer(text)}


def _collect_cell_terms(cell: StoredMemoryCell) -> set[str]:
    terms = set(cell.context_tags)
    terms |= _tokenize(cell.content)
    terms |= _tokenize(cell.context_summary)
    if cell.active_pack_id:
        terms |= _tokenize(cell.active_pack_id)
    if cell.baseline_app_version:
        terms |= _tokenize(cell.baseline_app_version)
    if cell.baseline_framework_version:
        terms |= _tokenize(cell.baseline_framework_version)
    return {t.lower() for t in terms}


def _hint_score(
    cell: StoredMemoryCell,
    *,
    query_text: str = "",
    objective: str = "",
    active_pack_id: str | None = None,
    preferred_scope: str | None = None,
    baseline_app_version: str | None = None,
    baseline_framework_version: str | None = None,
) -> tuple[int, int, int, int]:
    """Return weighted hint scores for a cell.

    Order of returned components is significant and deterministic:
    1. query/objective overlap
    2. preferred scope fit
    3. active pack match
    4. baseline match
    """
    cell_terms = _collect_cell_terms(cell)
    query_terms = _tokenize(query_text)
    objective_terms = _tokenize(objective)
    overlap_score = (len(cell_terms & query_terms) * 5) + (len(cell_terms & objective_terms) * 3)

    scope_fit = 0
    if preferred_scope is not None and cell.context_scope == preferred_scope:
        scope_fit = 6

    pack_match = 0
    if active_pack_id and cell.active_pack_id == active_pack_id:
        pack_match = 5

    baseline_match = 0
    if baseline_app_version and cell.baseline_app_version == baseline_app_version:
        baseline_match += 2
    if baseline_framework_version and cell.baseline_framework_version == baseline_framework_version:
        baseline_match += 2

    return (overlap_score, scope_fit, pack_match, baseline_match)


def _cell_score(
    cell: StoredMemoryCell,
    *,
    query_text: str = "",
    objective: str = "",
    active_pack_id: str | None = None,
    preferred_scope: str | None = None,
    baseline_app_version: str | None = None,
    baseline_framework_version: str | None = None,
) -> tuple[int, int, int, int, int, int, str]:
    """Deterministic ranking for bounded context injection.

    Relevance is approximated using:
    - optional query/objective overlap
    - optional preferred scope / active-pack / baseline hints
    - explicit scope
    - number of tags present
    - recency fallback via created_at string ordering

    When no hints are supplied, behavior remains backward compatible with the
    current scope/tag/recency ranking model.
    """
    overlap_score, scope_fit, pack_match, baseline_match = _hint_score(
        cell,
        query_text=query_text,
        objective=objective,
        active_pack_id=active_pack_id,
        preferred_scope=preferred_scope,
        baseline_app_version=baseline_app_version,
        baseline_framework_version=baseline_framework_version,
    )
    scope_weight = _SCOPE_WEIGHT.get(cell.context_scope, 0)
    tag_weight = len(cell.context_tags)
    return (
        overlap_score,
        scope_fit,
        pack_match,
        baseline_match,
        scope_weight,
        tag_weight,
        cell.created_at,
    )


def _rank_cells(
    cells: list[StoredMemoryCell],
    *,
    query_text: str = "",
    objective: str = "",
    active_pack_id: str | None = None,
    preferred_scope: str | None = None,
    baseline_app_version: str | None = None,
    baseline_framework_version: str | None = None,
) -> list[StoredMemoryCell]:
    return sorted(
        cells,
        key=lambda cell: _cell_score(
            cell,
            query_text=query_text,
            objective=objective,
            active_pack_id=active_pack_id,
            preferred_scope=preferred_scope,
            baseline_app_version=baseline_app_version,
            baseline_framework_version=baseline_framework_version,
        ),
        reverse=True,
    )


def format_memory_cells_for_prompt(
    cells: list[StoredMemoryCell],
    *,
    query_text: str = "",
    objective: str = "",
    active_pack_id: str | None = None,
    preferred_scope: str | None = None,
    baseline_app_version: str | None = None,
    baseline_framework_version: str | None = None,
) -> str:
    """Format StoredMemoryCells into a deterministic, bounded context block.

    Returns empty string if no cells exist.
    """
    if not cells:
        return ""

    ranked = _rank_cells(
        cells,
        query_text=query_text,
        objective=objective,
        active_pack_id=active_pack_id,
        preferred_scope=preferred_scope,
        baseline_app_version=baseline_app_version,
        baseline_framework_version=baseline_framework_version,
    )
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
    *,
    query_text: str = "",
    objective: str = "",
    active_pack_id: str | None = None,
    preferred_scope: str | None = None,
    baseline_app_version: str | None = None,
    baseline_framework_version: str | None = None,
) -> str:
    """Fetch memory cells for a session and format for prompt injection.

    Returns empty string if no cells exist (preserving baseline behavior).
    Optional hints improve retrieval ranking when available.
    """
    cells = store.get_memory_cells(session_id)
    if not cells:
        return ""

    formatted = format_memory_cells_for_prompt(
        cells,
        query_text=query_text,
        objective=objective,
        active_pack_id=active_pack_id,
        preferred_scope=preferred_scope,
        baseline_app_version=baseline_app_version,
        baseline_framework_version=baseline_framework_version,
    )
    log.debug(
        "Injecting %d memory cells for session %s (%d chars, hinted=%s)  %s",
        len(cells), session_id, len(formatted),
        bool(query_text or objective or active_pack_id or preferred_scope),
        trace_fields(),
    )
    return formatted
