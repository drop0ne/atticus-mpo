"""
services/distillation_service.py
─────────────────────────────────
Transcript distillation pipeline for ATTICUS v5.0.0-beta.1.

When a child worker completes, this service distills its transcript
into a concise finding and saves it as a StoredMemoryCell linked
to the parent session.

Cost attribution: distillation cost is returned to the caller so
it can be attributed to the PARENT session's usage path (the parent
is the entity consuming the summary).

This module does NOT import Tkinter.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from core.logging_config import get_logger
from core.session_executor import SessionTurnExecutor, SessionTurnResult
from core.trace_context import trace_fields
from core.types import StoredMemoryCell, now_iso
from persistence.sqlite_store import SqliteStore
from services.cost_service import estimate_turn_cost

log = get_logger("distillation_service")

_DISTILL_SYSTEM_PROMPT = (
    "You are a research distillation assistant. "
    "Summarize the following child-worker transcript into concise, "
    "actionable findings for the parent session. "
    "Be specific, factual, and brief. "
    "Do not include preamble or meta-commentary."
)


@dataclass(frozen=True, slots=True)
class DistillationResult:
    """Result of distilling a child transcript."""

    cell: StoredMemoryCell
    input_tokens: int
    output_tokens: int
    cost_usd: float
    success: bool
    error: str = ""


class DistillationService:
    """Distills child worker transcripts into parent-usable StoredMemoryCells.

    Usage:
        svc = DistillationService(store)
        result = svc.distill(
            executor=adapter,
            parent_session_id="parent-abc",
            child_session_id="child-xyz",
            transcript_lines=("line1", "line2"),
        )
    """

    def __init__(self, store: SqliteStore) -> None:
        self._store = store

    def distill(
        self,
        *,
        executor: SessionTurnExecutor,
        parent_session_id: str,
        child_session_id: str,
        transcript_lines: tuple[str, ...],
    ) -> DistillationResult:
        """Distill a child transcript and save as a StoredMemoryCell.

        The executor is called synchronously on the current thread.
        Cost is estimated and returned (not persisted here — the caller
        must attribute it to the parent session's usage).
        """
        log.info(
            "Distilling child %s for parent %s (%d lines)  %s",
            child_session_id, parent_session_id, len(transcript_lines),
            trace_fields(),
        )

        try:
            result: SessionTurnResult = executor(
                system_prompt=_DISTILL_SYSTEM_PROMPT,
                transcript_context=transcript_lines,
                objective="Summarize child worker findings for parent reuse",
                on_chunk=None,
                stop_event=None,
            )
        except Exception as exc:  # DEBT-02: provider SDK boundary — distillation call
            log.error("Distillation LLM call failed: %s  %s", exc, trace_fields())
            empty_cell = StoredMemoryCell(
                id=uuid.uuid4().hex[:12],
                session_id=parent_session_id,
                source_worker_id=child_session_id,
                content=f"[distillation failed: {type(exc).__name__}]",
                created_at=now_iso(),
            )
            self._store.save_memory_cell(empty_cell)
            return DistillationResult(
                cell=empty_cell,
                input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
                success=False,
                error=str(exc),
            )

        if not result.success:
            log.warning(
                "Distillation LLM returned failure: %s  %s",
                result.error, trace_fields(),
            )
            error_cell = StoredMemoryCell(
                id=uuid.uuid4().hex[:12],
                session_id=parent_session_id,
                source_worker_id=child_session_id,
                content=f"[distillation error: {result.error}]",
                created_at=now_iso(),
            )
            self._store.save_memory_cell(error_cell)
            return DistillationResult(
                cell=error_cell,
                input_tokens=result.input_tokens or 0,
                output_tokens=result.output_tokens,
                cost_usd=0.0,
                success=False,
                error=result.error,
            )

        # Estimate cost using the existing pricing catalog
        cost = estimate_turn_cost(
            result.provider,
            result.model_id,
            result.input_tokens or 0,
            result.output_tokens,
        )

        cell = StoredMemoryCell(
            id=uuid.uuid4().hex[:12],
            session_id=parent_session_id,
            source_worker_id=child_session_id,
            content=result.text.strip(),
            created_at=now_iso(),
        )
        self._store.save_memory_cell(cell)

        log.info(
            "Distillation complete: cell=%s cost=$%.6f tokens_in=%d tokens_out=%d  %s",
            cell.id, cost, result.input_tokens or 0, result.output_tokens,
            trace_fields(),
        )
        return DistillationResult(
            cell=cell,
            input_tokens=result.input_tokens or 0,
            output_tokens=result.output_tokens,
            cost_usd=cost,
            success=True,
        )
