"""
services/transcript_export.py
──────────────────────────────
Transcript export service — delegates to the unified formatter.

D130: All transcript formatting must use services/formatting.py.
"""

from __future__ import annotations

from collections.abc import Sequence

from core.logging_config import get_logger
from core.trace_context import trace_fields
from core.types import Turn
from services.formatting import format_transcript_markdown

log = get_logger("transcript_export")


class TranscriptExportService:
    """Formats transcript turns for export (clipboard, file)."""

    def to_markdown(self, turns: Sequence[Turn], objective: str = "") -> str:
        """Format a sequence of turns into a clean Markdown document."""
        log.info("Exporting %d turns to markdown  %s", len(turns), trace_fields())
        return format_transcript_markdown(turns, objective=objective)
