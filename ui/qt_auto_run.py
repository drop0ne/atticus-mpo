"""Project one headless Auto run onto its selected conversation, on the GUI thread."""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from core.errors import PersistenceError
from core.events import OUTPUT_CHUNK, TURN_COMPLETED, TURN_STARTED, SessionEvent
from core.session import WorkerSession
from core.types import ProviderName
from persistence.sqlite_store import AutoTurnReceipt, SqliteStore
from services.bridge_run import (
    BridgeRunPlan,
    auto_turn_cost,
    validate_paid_budget,
    validate_session_budget,
)
from services.conversation_service import ConversationService
from services.transcript_manager import TranscriptManager


@dataclass(frozen=True)
class ActiveTurn:
    number: int
    provider: ProviderName
    model: str


def _tokens(value: object) -> int | None:
    if value is None:
        return None
    if type(value) is not int or value < 0:
        raise ValueError("Invalid provider token count.")
    return value


class AutoRun:
    """A durable acknowledgement is the only permission for another dispatch."""

    def __init__(
        self, plan: BridgeRunPlan, worker: WorkerSession, service: ConversationService,
        transcript: TranscriptManager, store: SqliteStore, status: Callable[[str], None],
    ) -> None:
        self.plan = plan
        self.worker = worker
        self.service = service
        self.transcript = transcript
        self.store = store
        self.status = status
        self.active: ActiveTurn | None = None
        self.last_chunk = 0
        self.saved = 0
        self._receipts: list[AutoTurnReceipt] = []
        self.partial_saved = False

    def progress(self, message: str) -> str:
        return f"Bridge Auto · {self.saved}/{self.plan.turn_limit} saved · {self.plan.turn_limit - self.saved} remaining · {message}"

    def consume(self, event: SessionEvent) -> bool:
        if event.session_id != self.worker.session_id or event.event_type not in (
            TURN_STARTED, OUTPUT_CHUNK, TURN_COMPLETED,
        ):
            return False
        payload = event.payload
        if event.event_type == OUTPUT_CHUNK and not payload.get("streaming"):
            return False
        number = payload.get("turn_number")
        if type(number) is not int or number < 1:
            raise ValueError("Missing or invalid Auto turn number.")
        if number <= self.saved:
            return False
        if number != self.saved + 1 or number > self.plan.turn_limit:
            raise ValueError("Out-of-sequence Auto turn.")
        expected = self.plan.participants[(number - 1) % len(self.plan.participants)]
        if payload.get("provider") != expected.value:
            raise ValueError("Unexpected Auto provider.")
        if event.event_type == TURN_STARTED:
            model = payload.get("model_id")
            if not isinstance(model, str) or not model.strip():
                raise ValueError("Missing Auto model identity.")
            turn = ActiveTurn(number, expected, model)
            if self.active == turn:
                return False
            if self.active is not None:
                raise ValueError("Conflicting Auto turn start.")
            self.active = turn
            self.last_chunk = 0
            self.transcript.begin_stream(expected)
            self.status(self.progress(f"Turn {number}: {expected.value} · {model}"))
        elif self.active is None:
            raise ValueError("Received Auto output without a matching turn start.")
        elif payload.get("model_id") != self.active.model:
            raise ValueError("Mismatched Auto model identity.")
        elif event.event_type == OUTPUT_CHUNK:
            sequence = payload.get("chunk_number")
            if type(sequence) is not int or sequence < 1:
                raise ValueError("Missing or invalid Auto chunk number.")
            if sequence <= self.last_chunk:
                return False
            if sequence != self.last_chunk + 1:
                raise ValueError("Missing Auto streaming chunk.")
            chunk = payload.get("text")
            if not isinstance(chunk, str):
                raise ValueError("Malformed streaming preview.")
            self.transcript.append_chunk(chunk)
            self.last_chunk = sequence
        else:
            self._complete(self.active, payload)
        return True

    def _complete(self, turn: ActiveTurn, payload: dict[str, object]) -> None:
        text, complete = payload.get("text"), payload.get("complete")
        if not isinstance(text, str) or not isinstance(complete, bool):
            raise ValueError("Malformed provider completion.")
        stop_reason = ""
        if not text.strip():
            # Empty terminal is never evidence that a complete turn can advance.
            text = self.transcript.pending_text
            complete = False
            stop_reason = "Provider returned no terminal text."
        if payload.get("cancelled") or payload.get("error"):
            complete = False
        in_tokens = _tokens(payload.get("input_tokens"))
        out_tokens = None if payload.get("output_tokens_known") is False else _tokens(payload.get("output_tokens"))
        cost = auto_turn_cost(turn.provider, turn.model, in_tokens, out_tokens)
        receipt = AutoTurnReceipt(
            self.worker.session_id, turn.number, turn.provider.value,
            turn.model, in_tokens, out_tokens, cost, complete,
        )
        if self.service.session_id != self.plan.session_id:
            # A changed selection cannot acknowledge or display this turn.
            # Keep its original parent's billing evidence for recovery.
            self.store.hold_failed_auto(self.plan.session_id, receipt)
            self.active = None
            return
        try:
            self._save(turn, text, in_tokens, out_tokens, cost, complete)
        except (PersistenceError, sqlite3.Error) as exc:
            self.store.hold_failed_auto(self.plan.session_id, receipt)
            self.worker.acknowledge_turn(
                self.worker.session_id, turn.number, turn.provider.value, saved=False, stop_reason=str(exc),
            )
            raise
        if self.plan.max_spend_usd is not None:
            # The response is committed. A failed check must stop continuation
            # with a positive save acknowledgement, never replay the write.
            try:
                if any(p != ProviderName.OLLAMA for p in self.plan.participants):
                    self._receipts.append(receipt)
                    validate_paid_budget(self.store, self.plan.session_id, self.plan.max_spend_usd,
                                         expected=tuple(self._receipts))
                else:
                    session = self.store.get_session(self.plan.session_id)
                    if session is None:
                        raise PersistenceError("Session disappeared after storing Auto response.")
                    validate_session_budget(session, self.plan.max_spend_usd, cost is None)
            except (PersistenceError, sqlite3.Error):
                stop_reason = "Cannot verify session spending after saving this turn."
            except ValueError as exc:
                stop_reason = str(exc)
        self.worker.acknowledge_turn(
            self.worker.session_id, turn.number, turn.provider.value, saved=True, stop_reason=stop_reason,
        )

    def _save(
        self, turn: ActiveTurn, text: str, inputs: int | None, outputs: int | None,
        cost: float | None, complete: bool,
    ) -> None:
        # Never retry a failed terminal write as a second write of its preview.
        self.active = None
        self.transcript.cancel_stream()
        self.service.commit_auto_response(
            self.plan.session_id, run_id=self.worker.session_id, turn_number=turn.number,
            provider=turn.provider, model_id=turn.model, text=text,
            input_tokens=inputs, output_tokens=outputs, cost_usd=cost, complete=complete,
        )
        self.saved = turn.number
        self.partial_saved = bool(text.strip() and not complete)

    def finish(self, reason: str) -> str:
        turn = self.active
        if turn is not None and self.transcript.pending_text.strip() and self.service.session_id == self.plan.session_id:
            self._save(turn, self.transcript.pending_text, None, None,
                       auto_turn_cost(turn.provider, turn.model, None, None), False)
        else:
            self.transcript.cancel_stream()
        if self.partial_saved:
            reason += " Partial response retained."
        return self.progress(reason)
