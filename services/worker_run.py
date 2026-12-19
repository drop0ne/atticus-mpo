"""Owner-thread lifecycle for one operator-launched, parent-bound worker."""
from __future__ import annotations

import sqlite3
import weakref
from dataclasses import dataclass, replace
from time import monotonic
from typing import TYPE_CHECKING

from core.errors import PersistenceError
from core.events import OUTPUT_CHUNK, TURN_COMPLETED, TURN_STARTED, SessionEvent
from core.measurements import measured_tokens
from core.session import SessionState, WorkerSession
from core.types import ProviderName
from core.worker_delivery import WorkerDelivery
from services.bridge_run import auto_turn_cost, validate_paid_budget, validate_session_budget
from services.provider_history import eligible_history

if TYPE_CHECKING:
    from core.results import MissionResult
    from persistence.sqlite_store import SqliteStore
    from services.conversation_service import ConversationService
    from services.worker_plan import WorkerPlan


@dataclass(frozen=True, slots=True)
class StagedResponse:
    number: int
    text: str
    complete: bool
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    usage_saved: bool


@dataclass(frozen=True, slots=True)
class WorkerSnapshot:
    state: str
    message: str
    terminal: bool
    preview: str
    elapsed_seconds: int
    responses: tuple[StagedResponse, ...]
    instructions: tuple[str, ...]
    can_pause: bool
    can_resume: bool
    can_finish: bool
    can_export: bool
    can_discard: bool
    can_retry: bool = False


class OperatorSession(WorkerSession):
    """Check a bound plan even when a headless caller starts it directly.

    The check runs on the caller's thread. The worker thread never needs a
    reference to a store, the registry or a desktop controller.
    """

    _owner: weakref.ReferenceType[WorkerRun] | None = None

    def bind_launch(self, owner: WorkerRun) -> None:
        self._owner = weakref.ref(owner)

    def start(self) -> None:
        owner = self._owner() if self._owner is not None else None
        if self._owner is not None and owner is None:
            raise ValueError("Worker launch owner is no longer available.")
        try:
            if owner is not None and self.state == SessionState.CREATED and not self._cancel.is_set():
                owner.check_dispatch()
            self._owner = None
            super().start()
        except BaseException:
            if owner is not None:
                owner.abandon_launch()
            raise


class WorkerRun:
    """Poll only on the SQLite owner thread. The worker never owns the store."""

    def __init__(self, plan: WorkerPlan, worker: WorkerSession,
                 service: ConversationService, store: SqliteStore) -> None:
        self._identity = plan.bind(worker)
        if not service.owns_store(store):
            raise PersistenceError("The original Worker parent or store is unavailable.")
        self._plan = plan
        self._worker = worker
        self._pending: WorkerDelivery | None = None
        self._service = service
        self._store = store
        self._started = monotonic()
        self._ended: float | None = None
        self._terminal_state = ''
        self._active: int | None = None
        self._chunks: list[str] = []
        self._responses: list[StagedResponse] = []
        self._instructions: list[str] = []
        self._error = ""
        self._message = ""
        self._discard = False
        self._success = False

        # Refuse a reset from admission through the final poll, including
        # pauses. Registration holds neither a transaction nor a lock open.
        store.hold_worker(self._identity)
        try:
            if store.get_session(plan.parent_id) is None:
                raise PersistenceError("The original Worker parent or store is unavailable.")
            seed = worker.seed_turns
            if seed and store.has_previous_reset(plan.parent_id):
                # A launch dialog or caller can retain an older frozen plan.
                # Permit filtered context in order, without reusing a turn.
                current = iter(eligible_history(store.load_turns(plan.parent_id)))
                if not all(turn in current for turn in seed):
                    raise PersistenceError("Worker context is stale after reset. Prepare a fresh plan.")
            self.check_dispatch()
            # Keep the source binding separate from the live reset guard.
            store.bind_worker_execution(self._identity)
            if isinstance(worker, OperatorSession):
                worker.bind_launch(self)
        except BaseException:
            try:
                if worker.state == SessionState.CREATED:
                    worker.cancel_and_discard()
            finally:
                store.release_worker(self._identity)
            raise

    @property
    def plan(self) -> WorkerPlan:
        return self._plan

    @property
    def worker(self) -> WorkerSession:
        return self._worker

    def snapshot(self) -> WorkerSnapshot:
        state = self.worker.state
        terminal = self._ended is not None
        ready = not (terminal or self._discard or self._error)
        paused = ready and state == SessionState.PAUSED_FOR_OPERATOR and self._active is None
        message = self._error or self._message
        if self._discard and not terminal and not self._error:
            message = "Cancellation requested. Waiting for the active request and its usage."
        return WorkerSnapshot(
            self._terminal_state or state.value, message, terminal, "".join(self._chunks),
            int((self._ended or monotonic()) - self._started),
            tuple(self._responses), tuple(self._instructions),
            bool(ready and state == SessionState.RUNNING), bool(paused), bool(paused),
            bool((paused or self._success) and self._responses), bool(ready), self._pending is not None,
        )

    def pause(self) -> None:
        if not self.snapshot().can_pause:
            raise ValueError("The worker cannot pause in its current state.")
        self.worker.request_interrupt()

    def _budget_stop(self) -> str:
        limit = self.plan.max_spend_usd
        try:
            if limit is not None and self.plan.provider != ProviderName.OLLAMA:
                validate_paid_budget(self._store, self.plan.parent_id, limit)
            else:
                parent = self._store.get_session(self.plan.parent_id)
                if parent is None:
                    raise PersistenceError("The original worker parent no longer exists.")
                if limit is not None:
                    validate_session_budget(parent, limit, False)
        except ValueError as exc:
            return str(exc)
        return ""

    def check_dispatch(self) -> None:
        """A prepared plan holds the period open, never a spending allowance."""
        if self._ended is not None:
            raise ValueError("This Worker has already ended.")
        reason = self._budget_stop()
        if reason:
            raise ValueError(reason)

    def resume(self, instruction: str) -> None:
        if not self.snapshot().can_resume or not instruction.strip():
            raise ValueError("Enter an instruction while the worker is paused.")
        self.check_dispatch()
        self.worker.send_instruction(instruction.strip())
        self._instructions.append(instruction.strip())

    def finish(self) -> None:
        if not self.snapshot().can_finish:
            raise ValueError("Finish is available at a paused turn boundary.")
        self.worker.finish()

    def discard(self) -> None:
        if self._ended is None and not self._discard:
            if self.worker.state == SessionState.CREATED:
                self.abandon_launch()
            else:
                self._discard = True
                self.worker.cancel_and_discard()

    def abandon_launch(self) -> None:
        """Clean up setup or thread-start failure when no polling loop will run."""
        if self._ended is None and self.worker.state in (SessionState.CREATED, SessionState.STARTING):
            # A caller may still hold the underlying session after a failed launch.
            self.worker.cancel_and_discard()
            self._discard = True
            self._terminal_state = SessionState.DISCARDED.value
            self._ended = monotonic()
            self._store.release_worker(self._identity)

    def _handoff(self, delivery: WorkerDelivery) -> bool:
        key, text = delivery.render()
        return self._service.handoff_worker_output(
            self._identity.parent_id, run_id=self._identity.run_id, handoff_id=key,
            text=text, internal=delivery.internal, delivery=delivery,
        )

    def export(self, turn_number: int | None = None, *, selection: tuple[int, int] | None = None) -> bool:
        """Export a finalized response or its half-open Unicode code point range."""
        if turn_number is not None and type(turn_number) is not int:
            raise ValueError('Select a valid Worker turn number.')
        if not self.snapshot().can_export:
            raise ValueError("Only finalized worker output at a stable boundary can be sent.")
        selected = next((r for r in reversed(self._responses)
                         if r.complete and r.usage_saved and (turn_number is None or r.number == turn_number)), None)
        if selected is None:
            raise ValueError("Select a finalized worker response.")
        return self._handoff(WorkerDelivery(self._identity, (selected.text,), selected.number, selection))

    def poll(self) -> None:
        if self._ended is not None:
            return
        self._drain()
        result = self.worker.get_result()
        if result is not None:
            # Final status and the event queue are published separately. A final
            # terminal may arrive between the first drain and this result read.
            self._drain()
            try:
                self._reconcile(result)
            finally:
                self._store.release_worker(self._identity)

    def _drain(self) -> None:
        for event in self.worker.drain_events():
            try:
                self._consume(event)
            except (PersistenceError, sqlite3.Error, ValueError) as exc:
                if not self._error:
                    self._error = str(exc)
                self.discard()
                # Even a cancelled interactive worker waits for its owner to
                # reconcile billable completions. Reject a malformed completion
                # promptly when its run, provider and pending turn are known.
                if (event.event_type == TURN_COMPLETED and self._active is not None
                        and event.session_id == self.worker.session_id
                        and event.payload.get("turn_number") == self._active
                        and event.payload.get("provider") == self.plan.provider.value):
                    self.worker.acknowledge_worker_turn(
                        self.worker.session_id, self._active, self.plan.provider.value,
                        usage_saved=False, stop_reason=self._error,
                    )

    def _consume(self, event: SessionEvent) -> None:
        if event.session_id != self._identity.run_id or event.event_type not in (
            TURN_STARTED, TURN_COMPLETED, OUTPUT_CHUNK,
        ):
            return
        p = event.payload
        if event.event_type == OUTPUT_CHUNK and not p.get("streaming"):
            return
        if (self.worker.session_id != self._identity.run_id or p.get("parent_id") != self._identity.parent_id
                or p.get("chunk_id") != self._identity.chunk_id):
            raise ValueError("Worker event belongs to a different execution or parent.")
        n = p.get("turn_number")
        if type(n) is not int or n < 1:
            raise ValueError("Missing worker turn identity.")
        if p.get("provider") != self.plan.provider.value or p.get("model_id") != self.plan.model_id:
            raise ValueError("Worker event disagrees with its frozen provider or model.")
        if n <= len(self._responses):
            return
        if n != len(self._responses) + 1 or n > self.plan.turn_limit:
            raise ValueError("Unexpected worker turn number.")
        if event.event_type == TURN_STARTED:
            if self._active is None:
                self._active = n
                self._chunks.clear()
        elif self._active != n:
            raise ValueError("Missing worker turn start.")
        elif event.event_type == OUTPUT_CHUNK:
            seq, chunk = p.get("chunk_number"), p.get("text")
            if type(seq) is not int or seq < 1 or not isinstance(chunk, str):
                raise ValueError("Invalid worker preview.")
            if seq <= len(self._chunks):
                return
            if seq != len(self._chunks) + 1:
                raise ValueError("Worker preview sequence has a gap.")
            self._chunks.append(chunk)
        else:
            self._terminal(n, p)

    def _terminal(self, number: int, p: dict[str, object]) -> None:
        text, complete = p.get("text"), p.get("complete")
        if not isinstance(text, str) or type(complete) is not bool:
            raise ValueError("Malformed worker completion.")
        ins = measured_tokens(p.get("input_tokens"))
        outs = None if p.get("output_tokens_known") is False else measured_tokens(p.get("output_tokens"))
        cost = auto_turn_cost(self.plan.provider, self.plan.model_id, ins, outs)
        accepted = bool(complete and text.strip() and not p.get("error") and not p.get("cancelled"))
        response = StagedResponse(number, text if text.strip() else "".join(self._chunks),
                                  accepted, ins, outs, cost, False)
        self._responses.append(response)
        self._active = None
        self._chunks.clear()
        try:
            self._service.record_worker_usage(
                self.plan.parent_id, run_id=self.worker.session_id, turn_number=number,
                provider=self.plan.provider, model_id=self.plan.model_id, input_tokens=ins,
                output_tokens=outs, cost_usd=cost, complete=accepted, owner=self._identity,
                source=text if accepted else None,
            )
            self._responses[-1] = replace(response, usage_saved=True)
            stop = self._budget_stop()
        except (PersistenceError, sqlite3.Error) as exc:
            self.worker.acknowledge_worker_turn(self.worker.session_id, number, self.plan.provider.value,
                                                usage_saved=self._responses[-1].usage_saved, stop_reason=str(exc))
            raise
        if not self.worker.acknowledge_worker_turn(self.worker.session_id, number, self.plan.provider.value,
                                                   usage_saved=True, stop_reason=stop):
            raise ValueError("Usage recorded after the acknowledgement window closed. No result was imported.")

    def _reconcile(self, result: MissionResult) -> None:
        self._ended = monotonic()
        self._terminal_state = result.final_state
        if (result.session_id != self._identity.run_id or result.chunk_id != self._identity.chunk_id
                or result.goal != self._identity.objective):
            self._error = "Terminal worker identity mismatch."
            return
        self._message = "; ".join(result.errors) or result.report or result.final_state
        if self._responses and not self._responses[-1].usage_saved:
            try:
                self._store.retry_worker_usage(self._identity.parent_id)
            except (PersistenceError, sqlite3.Error, ValueError):
                # A peer can already have settled the bill while our store
                # remains unavailable. Report only what this owner verified.
                self._error += " Could not confirm Worker billing here. Finite paid requests require verified usage."
        if self._discard or result.discarded or not result.success or self._error:
            return
        if self._active or not self._responses or not all(r.complete and r.usage_saved for r in self._responses):
            self._error = "Worker ended without a complete, accounted sequence of responses."
            return
        self._pending = WorkerDelivery(self._identity, tuple(r.text for r in self._responses), result=result)
        self.retry_handoff()

    def retry_handoff(self) -> None:
        """Retry only a successful terminal batch. The store checks the receipt under the write lock."""
        if self._pending is None:
            raise ValueError("There is no completed Worker result awaiting storage.")
        try:
            self._handoff(self._pending)
        except (PersistenceError, sqlite3.Error) as exc:
            self._error = f"Worker output remains staged. Handoff to the original parent failed: {exc}"
            return
        self._pending = None
        self._error = ""
        self._success = True
        self._message += " Finalized responses saved to the parent as an internal worker result."
