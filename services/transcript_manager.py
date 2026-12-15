"""
services/transcript_manager.py
──────────────────────────────
Single source of transcript truth for UI rendering.

Owns committed turns (delegated to ConversationService) and at most one
pending/streaming turn.  The UI reads exclusively from
``get_renderable_turns()`` and never treats widget text as authoritative.

Sprint: UI-TRANSCRIPT-HANDOFF-001 (structural)
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from core.trace_context import trace_fields
from core.types import (
    ProviderName,
    Role,
    Turn,
    now_iso,
    speaker_for_provider,
)
from services.conversation_service import ConversationService
from services.provider_history import eligible_history

log = logging.getLogger(__name__)


@dataclass(slots=True)
class PendingTurn:
    """In-memory representation of a live streaming turn."""

    provider: ProviderName
    chunks: list[str] = field(default_factory=list)
    started_at: str = field(default_factory=now_iso)

    @property
    def text(self) -> str:
        return "".join(self.chunks)

    def as_turn(self) -> Turn:
        """Project as a Turn for rendering.  Not persisted."""
        return Turn(
            speaker=speaker_for_provider(self.provider),
            role=Role.ASSISTANT,
            text=self.text,
            created_at=self.started_at,
            token_count=0,
            visibility="user",
        )


class TranscriptManager:
    """Authoritative transcript state for the UI layer.

    Invariants
    ----------
    - At most one ``PendingTurn`` exists at a time.
    - ``begin_stream()`` deterministically closes any prior pending turn
      before opening a new one.
    - ``get_renderable_turns()`` is the *only* API the UI should call
      to decide what to display.
    - No DB write occurs from pending/preview state; only
      ``finalize_stream()`` commits durable data.
    """

    def __init__(self, svc: ConversationService) -> None:
        self._svc = svc
        self._pending: PendingTurn | None = None
        self._stream_epoch: int = 0

    # ── Stream lifecycle ─────────────────────────────────────────────

    def begin_stream(self, provider: ProviderName) -> None:
        """Start a new pending streaming turn.

        If a prior pending turn exists (e.g. model handoff mid-stream),
        it is discarded with a warning — the canonical finalize path
        should have closed it first.
        """
        if self._pending is not None:
            log.warning(
                "begin_stream(%s): discarding prior pending turn from %s",
                provider.value,
                self._pending.provider.value,
            )
            self._pending = None
        self._stream_epoch += 1
        self._pending = PendingTurn(provider=provider)
        log.debug("begin_stream: %s epoch=%d  %s", provider.value, self._stream_epoch, trace_fields())

    def append_chunk(self, chunk: str) -> None:
        """Append a streaming text chunk to the active pending turn."""
        if self._pending is not None:
            self._pending.chunks.append(chunk)

    def finalize_stream(self, token_count: int) -> Turn:
        """Commit the pending turn to ConversationService.

        Returns the committed Turn.  Clears pending state.

        B4 Hotfix (P0): Fail-loud if called with no pending turn or
        if pending turn has empty text (would create ghost entry).
        """
        pending = self._pending
        if pending is None:
            msg = (
                "finalize_stream called with no pending turn — "
                "this indicates a stream lifecycle violation"
            )
            log.error(msg)
            raise RuntimeError(msg)
        self._pending = None
        self._stream_epoch += 1

        # B4 Hotfix (P0): Warn if finalizing with empty text
        if not pending.text.strip():
            log.warning(
                "finalize_stream: empty text for %s (%d chunks, %d tokens) — "
                "creating turn anyway for audit trail",
                pending.provider.value,
                len(pending.chunks),
                token_count,
            )

        log.info(
            "finalize_stream: provider=%s, tokens=%d, chunks=%d, text_len=%d  %s",
            pending.provider.value,
            token_count,
            len(pending.chunks),
            len(pending.text),
            trace_fields(),
        )
        return self._svc.finalize_stream_turn(
            pending.provider, pending.text, token_count,
        )

    def cancel_stream(self) -> None:
        """Discard pending turn without committing."""
        if self._pending is not None:
            log.debug("cancel_stream: discarding %s  %s", self._pending.provider.value, trace_fields())
        self._pending = None
        self._stream_epoch += 1

    # ── Unified read interface ───────────────────────────────────────

    def get_renderable_turns(self) -> list[Turn]:
        """All committed turns plus the pending turn (if any).

        This is the ONLY source the UI should read from for display.
        """
        turns = self._svc.get_transcript()
        if self._pending is not None:
            turns.append(self._pending.as_turn())
        return turns

    def get_committed_typed_turns(self) -> tuple[Turn, ...]:
        """Read-only snapshot of committed turns eligible for provider input.

        Excludes any pending/streaming turn.  Preserves per-turn speaker
        identity.  Used by the manual-send continuity seam to seed a new
        WorkerSession without routing through any string-parsing path.

        Returns an immutable tuple — callers must not attempt to mutate.
        """
        return eligible_history(self._svc.get_transcript())

    @property
    def is_streaming(self) -> bool:
        return self._pending is not None

    @property
    def pending_text(self) -> str:
        """Current pending turn text, empty if no stream active."""
        if self._pending is None:
            return ""
        return self._pending.text

    @property
    def stream_epoch(self) -> int:
        """Monotonic counter incremented on every stream state transition.

        Used by callers to detect stale renders / double commits when
        event processing order is ambiguous.
        """
        return self._stream_epoch

    @property
    def active_provider(self) -> ProviderName | None:
        return self._pending.provider if self._pending else None
