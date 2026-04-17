"""
tests/test_memory_engine_context_cells.py
─────────────────────────────────────────
Context-carrying memory cell tests for the v5.0.1 memory-engine upgrade.
"""
from __future__ import annotations

from core.types import StoredMemoryCell
from services.context_injection import format_memory_cells_for_prompt


class TestMemoryCellPromptFormatting:
    def test_format_includes_context_fields(self) -> None:
        cell = StoredMemoryCell(
            id="c1",
            session_id="s1",
            content="Worker found a continuity seam issue.",
            source_worker_id="worker-7",
            context_summary="Continuity seam diagnosis.",
            context_scope="project",
            context_tags=("continuity", "memory"),
            baseline_app_version="v5.0.1",
            baseline_framework_version="ATTICUS v6.4.1-HCII",
        )
        formatted = format_memory_cells_for_prompt([cell])
        assert "[Memory Context]" in formatted
        assert "Cell 1: c1" in formatted
        assert "Scope: project" in formatted
        assert "Worker: worker-7" in formatted
        assert "Baseline: v5.0.1 / ATTICUS v6.4.1-HCII" in formatted
        assert "Tags: continuity, memory" in formatted
        assert "Summary: Continuity seam diagnosis." in formatted
        assert "Finding: Worker found a continuity seam issue." in formatted

    def test_ranking_not_purely_recency(self) -> None:
        newer_global = StoredMemoryCell(
            id="newer-global",
            session_id="s1",
            content="Global note",
            created_at="2026-04-16T12:00:00+00:00",
            context_scope="global",
        )
        older_session = StoredMemoryCell(
            id="older-session",
            session_id="s1",
            content="Session-specific finding",
            created_at="2026-04-15T12:00:00+00:00",
            context_scope="session",
            context_tags=("active",),
        )
        formatted = format_memory_cells_for_prompt([newer_global, older_session])
        assert formatted.index("older-session") < formatted.index("newer-global")

    def test_query_hint_ranks_relevant_cell_above_scope_default(self) -> None:
        high_scope_generic = StoredMemoryCell(
            id="generic-session",
            session_id="s1",
            content="General session note with no retrieval language.",
            created_at="2026-04-16T12:00:00+00:00",
            context_scope="session",
        )
        lower_scope_relevant = StoredMemoryCell(
            id="relevant-project",
            session_id="s1",
            content="Implements query aware retrieval ranking for memory cells.",
            created_at="2026-04-15T12:00:00+00:00",
            context_scope="project",
            context_tags=("retrieval", "ranking"),
        )
        formatted = format_memory_cells_for_prompt(
            [high_scope_generic, lower_scope_relevant],
            query_text="query aware retrieval ranking",
            objective="improve memory-cell retrieval quality",
        )
        assert formatted.index("relevant-project") < formatted.index("generic-session")

    def test_pack_and_scope_hints_are_accepted(self) -> None:
        packet_cell = StoredMemoryCell(
            id="packet-cell",
            session_id="s1",
            content="Task packet finding.",
            context_scope="task_packet",
            active_pack_id="engineering_standard",
        )
        project_cell = StoredMemoryCell(
            id="project-cell",
            session_id="s1",
            content="Project note.",
            context_scope="project",
        )
        formatted = format_memory_cells_for_prompt(
            [project_cell, packet_cell],
            active_pack_id="engineering_standard",
            preferred_scope="task_packet",
        )
        assert formatted.index("packet-cell") < formatted.index("project-cell")

    def test_default_summary_and_fingerprint_are_usable(self) -> None:
        cell = StoredMemoryCell(
            id="auto",
            session_id="s1",
            content="This content should be reflected in the default summary.",
        )
        assert cell.context_summary.startswith("This content should be reflected")
        assert cell.context_fingerprint
