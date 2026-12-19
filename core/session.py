"""
core/session.py
───────────────
Headless WorkerSession state machine for the Worker Session architecture.

Phase 1 (D122): Implements the passive session runtime boundary.
Phase 3 (D125): Real provider-backed execution via SessionTurnExecutor.

The WorkerSession owns bounded task execution and local state,
communicates outward exclusively through queued SessionEvents,
and produces an immutable MissionResult on terminal completion.

Rules:
- strictly headless — no Tkinter imports, no UI callbacks
- when executor is None, uses the Phase 1 stub loop
- when executor is provided, runs real provider turns
- cooperative interruption via flags, not hard-kill
- daemon thread — will not block parent shutdown
- all session-to-UI communication is event-driven

State machine:
    CREATED → STARTING → RUNNING → COMPLETING → COMPLETED
                           ↓                        (success)
                    INTERRUPT_REQUESTED
                           ↓
                    PAUSED_FOR_OPERATOR
                           ↓
                        RESUMING → RUNNING  (cycle)
                           or
                        CANCELLED / DISCARDED

    Any state → FAILED  (on unhandled error)
    RUNNING / PAUSED → CANCELLED → DISCARDED  (on cancel_and_discard)
"""
from __future__ import annotations

import contextlib
import queue
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import replace as _dc_replace
from enum import StrEnum

from core.events import (
    COMPLETED,
    ERROR_RAISED,
    INSTRUCTION_RECEIVED,
    OUTPUT_CHUNK,
    SESSION_STARTED,
    STATUS_CHANGED,
    TURN_COMPLETED,
    TURN_STARTED,
    SessionEvent,
)
from core.logging_config import get_logger
from core.measurements import measured_tokens
from core.profiles import MissionProfile
from core.results import MissionResult
from core.session_executor import SessionTurnExecutor, SessionTurnResult, TypedTurnExecutor
from core.trace_context import current_trace, reset_trace, set_trace, trace_fields
from core.types import ProviderName, Role, Speaker, Turn
from core.work_chunk import WorkChunk
from core.worker_delivery import text_hash

# Type alias: given a provider name string, returns an executor for that provider
ExecutorFactory = Callable[[str], SessionTurnExecutor]

# Type alias: (provider, model_id, input_tokens, output_tokens) -> estimated cost USD
CostEstimator = Callable[[str, str, int, int], float]

# Type alias: called after each turn with result text; returns True to request pause
TurnInterceptor = Callable[[str], bool]

log = get_logger("session")

# ── Stub loop configuration ─────────────────────────────────────────────

_SAVE_ACK_TIMEOUT = 30.0  # seconds; loss of the owner must terminate the run
_STUB_STEPS = 5
_STUB_STEP_DELAY = 0.05  # seconds — fast for tests
_PAUSE_POLL_INTERVAL = 0.02  # poll interval while paused


# ── SessionState ─────────────────────────────────────────────────────────


class SessionState(StrEnum):
    """Worker session lifecycle states."""

    CREATED = "CREATED"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    INTERRUPT_REQUESTED = "INTERRUPT_REQUESTED"
    PAUSED_FOR_OPERATOR = "PAUSED_FOR_OPERATOR"
    RESUMING = "RESUMING"
    COMPLETING = "COMPLETING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    DISCARDED = "DISCARDED"
    FAILED = "FAILED"


# Terminal states — once entered, the session will not transition further.
_TERMINAL_STATES = frozenset({
    SessionState.COMPLETED,
    SessionState.CANCELLED,
    SessionState.DISCARDED,
    SessionState.FAILED,
})


# ── WorkerSession ────────────────────────────────────────────────────────


class WorkerSession:
    """Headless worker-session state machine.

    Instantiate from a WorkChunk, MissionProfile, and an optional
    SessionTurnExecutor, then call start() to launch the background
    daemon thread.  Observe progress via drain_events().  Retrieve
    the terminal result via get_result().

    When executor is None and executor_factory is None, runs Phase 1 stub.
    When executor is provided, runs single-provider turns.
    When executor_factory is provided with autonomous=True profile,
    runs deterministic multi-provider rotation (D131 Bridge Auto).

    An interactive_executor runs bounded typed requests for one operator-owned
    worker. After its owner stages output and acknowledges the usage receipt,
    the worker waits for an explicit instruction or finish decision.

    This class does NOT import Tkinter and does NOT write to any
    UI widgets.
    """

    def __init__(
        self,
        chunk: WorkChunk,
        profile: MissionProfile,
        executor: SessionTurnExecutor | None = None,
        executor_factory: ExecutorFactory | None = None,
        cost_estimator: CostEstimator | None = None,
        turn_interceptor: TurnInterceptor | None = None,
        *,
        seed_turns: tuple[Turn, ...] | None = None,
        typed_executor_factory: Callable[[str], TypedTurnExecutor] | None = None,
        interactive_executor: TypedTurnExecutor | None = None,
    ) -> None:
        self._session_id: str = uuid.uuid4().hex[:12]
        self._chunk = chunk
        self._profile = profile
        self._executor = executor
        self._executor_factory = executor_factory
        self._cost_estimator = cost_estimator
        self._turn_interceptor = turn_interceptor
        self._interactive = interactive_executor is not None
        if interactive_executor is not None:
            if (typed_executor_factory is not None or profile.autonomous
                    or not profile.multi_turn or profile.provider_rotation):
                raise ValueError("Interactive workers require one provider and manual continuation.")
            ProviderName(profile.provider)

            def interactive_factory(_provider: str) -> TypedTurnExecutor:
                return interactive_executor

            typed_executor_factory = interactive_factory
        self._typed_executor_factory = typed_executor_factory
        if typed_executor_factory is not None:
            if not self._interactive and (not profile.autonomous or not profile.provider_rotation):
                raise ValueError("Typed Auto requires an ordered rotation.")
            if type(profile.max_auto_turns) is not int or not 1 <= profile.max_auto_turns <= 50:
                raise ValueError("Acknowledged sessions require a turn limit of 1-50.")
            for provider in profile.provider_rotation:
                ProviderName(provider)
            if (executor is not None or executor_factory is not None
                    or turn_interceptor is not None or profile.max_transcript_depth):
                raise ValueError("Typed dispatch requires an exclusive, uncompressed execution path.")
        self._save_condition = threading.Condition()
        self._awaiting_save: tuple[int, str] | None = None
        self._save_outcome: tuple[bool, str] | None = None

        self._state = SessionState.CREATED
        self._state_lock = threading.Lock()
        self._operator_condition = threading.Condition(self._state_lock)
        self._resume_text: str | None = None

        # Outbound event queue — drained by the parent control plane
        self._event_queue: queue.Queue[SessionEvent] = queue.Queue()

        # Concurrency flags — set by parent, read by worker thread
        self._interrupt = threading.Event()
        self._cancel = threading.Event()

        # Operator instruction mailbox — parent writes, worker reads
        self._instruction_box: queue.Queue[str] = queue.Queue(maxsize=1)

        # Local transcript (append-only within the worker thread)
        self._transcript: list[str] = []

        # Typed seeded history — committed Turn records from the parent
        # continuity seam.  Populated directly from typed input without
        # routing through any string-parsing path; preserves per-turn
        # speaker identity across providers on the manual-send path.
        # In acknowledged Auto, the worker owns the seed and each durable
        # turn. Keep caller-owned mutable Turn instances outside that snapshot.
        self._seed_turns = tuple(_dc_replace(turn) for turn in seed_turns or ())
        self._accepted_turns: list[Turn] = []

        # Terminal result — set once on completion
        self._result: MissionResult | None = None

        # Worker thread handle
        self._thread: threading.Thread | None = None

        # Budget tracking for max_spend_usd enforcement
        self._cumulative_cost: float = 0.0

    # ── Properties ────────────────────────────────────────────────────

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def state(self) -> SessionState:
        with self._state_lock:
            return self._state

    @property
    def seed_turns(self) -> tuple[Turn, ...]:
        """Typed seed turns populated at construction.

        Immutable snapshot of the committed history passed into
        ``__init__`` via ``seed_turns=``.  Preserves per-turn speaker
        identity for the manual-send continuity seam.
        """
        return tuple(_dc_replace(turn) for turn in self._seed_turns)

    # ── Public API ────────────────────────────────────────────────────

    def validate_interactive_owner(
        self, chunk: WorkChunk, profile: MissionProfile, adapter: TypedTurnExecutor,
    ) -> None:
        """A detached plan may own only the exact mission and adapter it built."""
        if (not self._interactive or self._chunk is not chunk or self._profile is not profile
                or self._typed_executor_factory is None
                or self._typed_executor_factory(profile.provider) is not adapter):
            raise ValueError("Worker execution and launch plan do not match.")

    def start(self) -> None:
        """Launch the background worker thread.

        May only be called once, from CREATED state.
        """
        with self._state_lock:
            if self._state != SessionState.CREATED:
                raise RuntimeError(
                    f"Cannot start session in state {self._state}; expected CREATED"
                )
            self._state = SessionState.STARTING

        self._emit(SESSION_STARTED, {"chunk_id": self._chunk.chunk_id})
        self._emit_status_changed(SessionState.STARTING)

        # Capture caller's trace context for thread-boundary propagation
        self._caller_trace = current_trace()

        self._thread = threading.Thread(
            target=self._run, name=f"worker-{self._session_id}", daemon=True,
        )
        self._thread.start()

    def request_interrupt(self) -> None:
        """Request a cooperative pause at the next safe boundary."""
        if self._interactive:
            with self._operator_condition:
                if self._state != SessionState.RUNNING or self._cancel.is_set():
                    raise ValueError("Pause is available while a worker request is running.")
                self._state = SessionState.INTERRUPT_REQUESTED
                self._emit_status_changed(self._state)
            return
        self._interrupt.set()

    def send_instruction(self, text: str) -> None:
        """Deliver an operator instruction to a paused session.

        The instruction is consumed by the worker thread when it
        transitions from PAUSED_FOR_OPERATOR → RESUMING → RUNNING.
        """
        if self._interactive:
            if not text.strip():
                raise ValueError("Enter an instruction to resume.")
            self._choose_continuation(text)
            return
        # Non-blocking put — if the box is full, replace the pending instruction
        try:
            self._instruction_box.put_nowait(text)
        except queue.Full:
            # Drain and replace
            with contextlib.suppress(queue.Empty):
                self._instruction_box.get_nowait()
            self._instruction_box.put_nowait(text)

    def finish(self) -> None:
        """End a paused typed worker without dispatching another request."""
        self._choose_continuation(None)

    def _choose_continuation(self, instruction: str | None) -> None:
        with self._operator_condition:
            if (not self._interactive or self._state != SessionState.PAUSED_FOR_OPERATOR
                    or self._cancel.is_set()):
                raise ValueError("Wait for the worker to pause before continuing or finishing.")
            self._resume_text = instruction
            self._state = SessionState.COMPLETING if instruction is None else SessionState.RESUMING
            self._emit_status_changed(self._state)
            self._operator_condition.notify_all()

    def _await_continuation(self) -> bool:
        """Consume one operator decision at an acknowledged response boundary."""
        with self._operator_condition:
            self._state = SessionState.PAUSED_FOR_OPERATOR
            self._emit_status_changed(self._state)
            self._operator_condition.wait_for(
                lambda: self._state != SessionState.PAUSED_FOR_OPERATOR or self._cancel.is_set(),
            )
            if self._cancel.is_set() or self._resume_text is None:
                return False
            text, self._resume_text = self._resume_text, None
            self._accepted_turns.append(Turn(Speaker.USER, Role.USER, text))
            self._transcript.append(f"[operator] {text}")
            self._emit(INSTRUCTION_RECEIVED, {"instruction": text})
            self._state = SessionState.RUNNING
            self._emit_status_changed(self._state)
            return True

    def cancel_and_discard(self) -> None:
        """Request cancellation.  The session will terminate into DISCARDED."""
        self._cancel.set()
        self._interrupt.set()  # also interrupt to break out of any wait
        with self._operator_condition:
            self._operator_condition.notify_all()
        with self._save_condition:
            self._save_condition.notify_all()

    def acknowledge_turn(
        self, run_id: str, turn_number: int, provider: str, *, saved: bool, stop_reason: str = "",
    ) -> bool:
        """Accept one durable owner decision for the exact pending completion."""
        if self._interactive:
            return False
        return self._acknowledge(run_id, turn_number, provider, saved, stop_reason)

    def acknowledge_worker_turn(
        self, run_id: str, turn_number: int, provider: str, *, usage_saved: bool, stop_reason: str = "",
    ) -> bool:
        """Confirm staging and durable usage accounting, including discarded requests."""
        if not self._interactive:
            return False
        return self._acknowledge(run_id, turn_number, provider, usage_saved, stop_reason)

    def _acknowledge(self, run_id: str, turn_number: int, provider: str, saved: bool, stop_reason: str) -> bool:
        with self._save_condition:
            if (run_id != self._session_id or self._awaiting_save != (turn_number, provider)
                    or self._save_outcome is not None or (self._cancel.is_set() and not self._interactive)):
                return False
            self._save_outcome = (saved, stop_reason)
            self._save_condition.notify_all()
            return True

    def drain_events(self) -> list[SessionEvent]:
        """Return all queued events without blocking."""
        events: list[SessionEvent] = []
        while True:
            try:
                events.append(self._event_queue.get_nowait())
            except queue.Empty:
                break
        return events

    def get_result(self) -> MissionResult | None:
        """Return the terminal MissionResult, or None if not yet complete."""
        return self._result

    # ── Internal state transitions ────────────────────────────────────

    def _set_state(self, new_state: SessionState) -> None:
        with self._state_lock:
            self._state = new_state

    def _emit(self, event_type: str, payload: dict[str, object] | None = None) -> None:
        event = SessionEvent(
            session_id=self._session_id,
            event_type=event_type,
            payload=payload or {},
        )
        self._event_queue.put(event)

    def _emit_status_changed(self, new_state: SessionState) -> None:
        self._emit(STATUS_CHANGED, {"state": new_state.value})

    # ── Worker thread entry point ─────────────────────────────────────

    def _run(self) -> None:
        """Worker thread entry point.

        Dispatches to _run_real() when an executor is available,
        or _run_stub() for the Phase 1 simulation loop.
        """
        # Restore caller's trace context enriched with worker identity
        _enriched_trace = _dc_replace(
            self._caller_trace,
            worker_id=self._session_id,
        )
        _trace_token = set_trace(_enriched_trace)
        try:
            self._set_state(SessionState.RUNNING)
            self._emit_status_changed(SessionState.RUNNING)

            if (self._executor is not None or self._executor_factory is not None
                    or self._typed_executor_factory is not None):
                self._run_real()
            else:
                self._run_stub()

        except Exception as exc:  # DEBT-02: session top-level safety net — must catch all to prevent silent thread death
            self._set_state(SessionState.FAILED)
            self._emit_status_changed(SessionState.FAILED)
            error_msg = f"{type(exc).__name__}: {exc}"
            self._emit(ERROR_RAISED, {"error": error_msg})

            self._result = MissionResult(
                session_id=self._session_id,
                chunk_id=self._chunk.chunk_id,
                goal=self._profile.goal,
                final_state=SessionState.FAILED.value,
                success=False,
                discarded=False,
                transcript=tuple(self._transcript),
                report="",
                errors=(error_msg,),
            )
        finally:
            reset_trace(_trace_token)

    def _run_real(self) -> None:
        """Real provider-backed execution path.

        Three modes governed by MissionProfile:
        1. Single-turn (multi_turn=False): one provider call, then COMPLETED
        2. Multi-turn interactive (multi_turn=True, autonomous=False):
           pauses between turns for operator instruction, [[DONE]] exits
        3. Autonomous rotation (autonomous=True): deterministic provider
           rotation without operator pause. Exits on [[DONE]] in output,
           cancel, or MAX_AUTO_TURNS safety cap.

        D131: Mode 3 uses executor_factory to create per-provider executors
        during the rotation cycle.
        """
        # Pre-flight: need at least one executor source
        if (self._executor is None and self._executor_factory is None
                and self._typed_executor_factory is None):
            error_msg = "No executor or executor_factory provided"
            self._set_state(SessionState.FAILED)
            self._emit_status_changed(SessionState.FAILED)
            self._emit(ERROR_RAISED, {"error": error_msg})
            self._result = MissionResult(
                session_id=self._session_id,
                chunk_id=self._chunk.chunk_id,
                goal=self._profile.goal,
                final_state=SessionState.FAILED.value,
                success=False, discarded=False,
                transcript=tuple(self._transcript),
                report="", errors=(error_msg,),
            )
            return

        # ── Pre-flight cancel check ──────────────────────────────
        if self._cancel.is_set():
            self._handle_cancel()
            return

        # ── Seed instruction ─────────────────────────────────────
        seed = self._profile.operator_seed_instructions
        if seed and self._interactive:
            self._accepted_turns.append(Turn(Speaker.USER, Role.USER, seed))
        if seed and self._typed_executor_factory is None:
            self._transcript.append(f"[operator seed] {seed}")
            self._emit(OUTPUT_CHUNK, {
                "text": f"[operator seed] {seed}",
                "step": 0, "total_steps": 1,
            })

        stop_reason = ""
        output_usage_known = True
        worker_input_total: int | None = 0
        turn_count = 0
        total_output_tokens = 0
        rotation = (self._profile.provider,) if self._interactive else self._profile.provider_rotation
        max_turns = self._profile.max_auto_turns
        last_provider = self._profile.provider
        last_model = self._profile.model if hasattr(self._profile, "model") else ""

        while True:
            # ── Cancel check at loop top ─────────────────────────
            if self._cancel.is_set():
                self._handle_cancel()
                return

            if self._typed_executor_factory is not None:
                # Both native modes advance only after their owner has resolved
                # the preceding result. Interactive workers also require input.
                provider = rotation[turn_count % len(rotation)]
                adapter = self._typed_executor_factory(provider)
                result, stop_reason = self._acknowledged_turn(adapter, provider, turn_count + 1)
                if self._cancel.is_set() or result.cancelled:
                    self._handle_cancel()
                    return
                turn_count += 1
                total_output_tokens += result.output_tokens
                if result.metrics.get("output_tokens_known") is False:
                    output_usage_known = False
                if self._interactive:
                    if result.input_tokens is None:
                        worker_input_total = None
                    elif worker_input_total is not None:
                        worker_input_total += result.input_tokens
                last_provider, last_model = result.provider, result.model_id
                if stop_reason:
                    break
                if turn_count == max_turns:
                    stop_reason = "Turn limit reached"
                    break
                if self._interactive and not self._await_continuation():
                    if self._cancel.is_set():
                        self._handle_cancel()
                        return
                    stop_reason = "Finished by operator"
                    break
                continue

            # ── Interrupt check (Request Pause) ──────────────────
            if self._interrupt.is_set():
                self._interrupt.clear()
                resumed = self._handle_interrupt()
                if not resumed:
                    return  # cancelled during pause
                # Check if operator sent [[DONE]] during pause
                if (
                    self._transcript
                    and self._transcript[-1].strip().upper() == "[OPERATOR] [[DONE]]"
                ):
                    break  # → normal completion

            # ── Safety cap (Part 3, D131) ────────────────────────
            if self._profile.autonomous and turn_count >= max_turns:
                self._transcript.append(
                    f"[safety] MAX_AUTO_TURNS ({max_turns}) reached — halting",
                )
                self._emit(OUTPUT_CHUNK, {
                    "text": f"[safety] MAX_AUTO_TURNS ({max_turns}) reached",
                    "step": turn_count, "total_steps": max_turns,
                })
                break  # → normal completion

            # ── Resolve executor for this turn ───────────────────
            if self._profile.autonomous and rotation and self._executor_factory is not None:
                provider_name = rotation[turn_count % len(rotation)]
                current_executor = self._executor_factory(provider_name)
            elif self._executor is not None:
                current_executor = self._executor
                provider_name = self._profile.provider
            else:
                # Shouldn't reach here due to pre-flight check
                break

            # ── Execute provider turn with deep stop propagation ─
            streamed = False

            def _on_chunk(chunk: str, _tc: int = turn_count, _pn: str = provider_name) -> None:
                nonlocal streamed
                streamed = True
                self._emit(OUTPUT_CHUNK, {
                    "text": chunk,
                    "step": _tc + 1,
                    "total_steps": max_turns if self._profile.autonomous else 0,
                    "streaming": True,
                    "provider": _pn,
                })

            # ── Transcript compression (DEBT-06, TDC-1 Phase 3) ─
            self._compress_transcript_if_needed()

            result = current_executor(
                system_prompt=self._profile.system_prompt,
                transcript_context=tuple(self._transcript),
                objective=self._chunk.objective or self._profile.goal,
                on_chunk=_on_chunk,
                stop_event=self._cancel,
            )

            # Ordinary sends publish measured usage before terminal state.
            # A discarded response must never become eligible history.
            cancelled = self._cancel.is_set() or result.cancelled
            if cancelled or not result.success:
                observed_input = measured_tokens(result.metrics.get("measured_input"))
                observed_output = measured_tokens(result.metrics.get("measured_output"))
                if observed_input is not None or observed_output is not None:
                    self._emit(TURN_COMPLETED, {
                        "text": "", "complete": False, "cancelled": cancelled,
                        "error": "" if cancelled else result.error or "Provider turn failed",
                        "provider": result.provider, "model_id": result.model_id,
                        "input_tokens": observed_input, "output_tokens": observed_output,
                        "turn_number": turn_count + 1, "finish_reason": result.finish_reason,
                    })
            if cancelled:
                self._handle_cancel()
                return

            # ── Failure → FAILED ─────────────────────────────────
            if not result.success:
                error_msg = result.error or "Provider turn failed"
                self._transcript.append(f"[error] {error_msg}")
                self._set_state(SessionState.FAILED)
                self._emit_status_changed(SessionState.FAILED)
                self._emit(ERROR_RAISED, {"error": error_msg})

                self._result = MissionResult(
                    session_id=self._session_id,
                    chunk_id=self._chunk.chunk_id,
                    goal=self._profile.goal,
                    final_state=SessionState.FAILED.value,
                    success=False, discarded=False,
                    transcript=tuple(self._transcript),
                    report="",
                    errors=(error_msg,),
                    metrics={
                        "provider": result.provider,
                        "model_id": result.model_id,
                        "turns_completed": turn_count,
                    },
                )
                return

            # ── Success — record turn ────────────────────────────
            self._transcript.append(result.text)
            if result.text and not streamed:
                self._emit(OUTPUT_CHUNK, {
                    "text": f"\n[{result.provider}] {result.text}",
                    "step": turn_count + 1,
                    "total_steps": max_turns if self._profile.autonomous else 0,
                    "final": True,
                    "provider": result.provider,
                })

            turn_count += 1
            total_output_tokens += result.output_tokens
            last_provider = result.provider
            last_model = result.model_id

            log.info(
                "Turn complete: provider=%s model=%s tokens=%d turn=%d  %s",
                result.provider, result.model_id, result.output_tokens,
                turn_count, trace_fields(),
            )

            # D132: Emit TURN_COMPLETED for incremental persistence —
            # legacy consumers persist asynchronously. Acknowledged Auto
            # resolves this event through its durable owner before advancing.
            self._emit(TURN_COMPLETED, {
                "text": result.text,
                "provider": result.provider,
                "model_id": result.model_id,
                "output_tokens": result.output_tokens,
                "input_tokens": result.input_tokens,
                "turn_number": turn_count,
                "finish_reason": result.finish_reason,
                "complete": result.complete,
            })

            # P0-3: Log incomplete turns explicitly
            if not result.complete:
                incomplete_tag = f"[incomplete: finish_reason={result.finish_reason}]"
                self._transcript.append(incomplete_tag)
                log.warning(
                    "Incomplete turn detected: provider=%s finish_reason=%s tokens=%d",
                    result.provider, result.finish_reason, result.output_tokens,
                )

            # ── Budget enforcement (alpha.4) ─────────────────────
            if (
                self._profile.max_spend_usd is not None
                and self._cost_estimator is not None
            ):
                turn_cost = self._cost_estimator(
                    result.provider,
                    result.model_id,
                    result.input_tokens or 0,
                    result.output_tokens,
                )
                self._cumulative_cost += turn_cost
                log.info(
                    "Budget check: turn_cost=$%.6f cumulative=$%.6f limit=$%.2f",
                    turn_cost, self._cumulative_cost, self._profile.max_spend_usd,
                )
                if self._cumulative_cost > self._profile.max_spend_usd:
                    budget_msg = (
                        f"System: Budget limit of ${self._profile.max_spend_usd} exceeded. "
                        f"Execution paused."
                    )
                    self._transcript.append(budget_msg)
                    self._emit(OUTPUT_CHUNK, {
                        "text": budget_msg,
                        "step": turn_count,
                        "total_steps": max_turns if self._profile.autonomous else 0,
                    })
                    self._set_state(SessionState.INTERRUPT_REQUESTED)
                    self._emit_status_changed(SessionState.INTERRUPT_REQUESTED)
                    self._set_state(SessionState.PAUSED_FOR_OPERATOR)
                    self._emit_status_changed(SessionState.PAUSED_FOR_OPERATOR)
                    # Wait for operator instruction or cancel
                    while True:
                        if self._cancel.is_set():
                            self._handle_cancel()
                            return
                        try:
                            instruction = self._instruction_box.get(
                                timeout=_PAUSE_POLL_INTERVAL,
                            )
                        except queue.Empty:
                            continue
                        self._transcript.append(f"[operator] {instruction}")
                        self._emit(INSTRUCTION_RECEIVED, {"instruction": instruction})
                        if instruction.strip().upper() == "[[DONE]]":
                            break
                        # Resume execution
                        self._set_state(SessionState.RESUMING)
                        self._emit_status_changed(SessionState.RESUMING)
                        self._set_state(SessionState.RUNNING)
                        self._emit_status_changed(SessionState.RUNNING)
                        break
                    # Check if [[DONE]] was the exit reason
                    if (
                        self._transcript
                        and self._transcript[-1].strip().upper() == "[OPERATOR] [[DONE]]"
                    ):
                        break

            # ── Turn interceptor (beta.1) ────────────────────────
            # Called after budget check; if it returns True, the turn
            # text contained a control signal and the coordinator
            # needs the parent to pause while it spawns a child.
            if self._turn_interceptor is not None:
                try:
                    should_pause = self._turn_interceptor(result.text)
                except Exception as exc:  # DEBT-02: callback boundary — interceptor is injected, can raise arbitrary errors
                    log.warning("Turn interceptor raised: %s", exc)
                    should_pause = False
                if should_pause:
                    log.info("Turn interceptor requested pause (spawn signal detected)")
                    self._set_state(SessionState.INTERRUPT_REQUESTED)
                    self._emit_status_changed(SessionState.INTERRUPT_REQUESTED)
                    self._set_state(SessionState.PAUSED_FOR_OPERATOR)
                    self._emit_status_changed(SessionState.PAUSED_FOR_OPERATOR)
                    # Wait for coordinator to resume us after child completes
                    while True:
                        if self._cancel.is_set():
                            self._handle_cancel()
                            return
                        try:
                            instruction = self._instruction_box.get(
                                timeout=_PAUSE_POLL_INTERVAL,
                            )
                        except queue.Empty:
                            continue
                        self._transcript.append(f"[operator] {instruction}")
                        self._emit(INSTRUCTION_RECEIVED, {"instruction": instruction})
                        if instruction.strip().upper() == "[[DONE]]":
                            break
                        self._set_state(SessionState.RESUMING)
                        self._emit_status_changed(SessionState.RESUMING)
                        self._set_state(SessionState.RUNNING)
                        self._emit_status_changed(SessionState.RUNNING)
                        break
                    if (
                        self._transcript
                        and self._transcript[-1].strip().upper() == "[OPERATOR] [[DONE]]"
                    ):
                        break

            # ── [[DONE]] detection in output (autonomous + multi-turn) ─
            if result.text and "[[DONE]]" in result.text:
                self._transcript.append("[auto] [[DONE]] detected in output — completing")
                break

            # ── Termination contract ─────────────────────────────

            # Single-turn: exit after one cycle
            if not self._profile.multi_turn and not self._profile.autonomous:
                break

            # Autonomous: continue rotation without pause
            if self._profile.autonomous:
                continue

            # Multi-turn interactive: pause for operator instruction
            self._set_state(SessionState.INTERRUPT_REQUESTED)
            self._emit_status_changed(SessionState.INTERRUPT_REQUESTED)
            self._set_state(SessionState.PAUSED_FOR_OPERATOR)
            self._emit_status_changed(SessionState.PAUSED_FOR_OPERATOR)

            while True:
                if self._cancel.is_set():
                    self._handle_cancel()
                    return

                try:
                    instruction = self._instruction_box.get(
                        timeout=_PAUSE_POLL_INTERVAL,
                    )
                except queue.Empty:
                    continue

                self._transcript.append(f"[operator] {instruction}")
                self._emit(INSTRUCTION_RECEIVED, {"instruction": instruction})

                if instruction.strip().upper() == "[[DONE]]":
                    break

                self._set_state(SessionState.RESUMING)
                self._emit_status_changed(SessionState.RESUMING)
                self._set_state(SessionState.RUNNING)
                self._emit_status_changed(SessionState.RUNNING)
                break

            # Check if [[DONE]] was the exit reason (multi-turn interactive)
            if (
                self._profile.multi_turn
                and not self._profile.autonomous
                and self._transcript
                and self._transcript[-1].strip().upper() == "[OPERATOR] [[DONE]]"
            ):
                break

        # ── Normal completion ────────────────────────────────────
        if self.state != SessionState.COMPLETING:
            self._set_state(SessionState.COMPLETING)
            self._emit_status_changed(SessionState.COMPLETING)

        report = (
            f"Completed {turn_count} turn(s) "
            f"({last_provider}/{last_model}): "
            f"{total_output_tokens} total output tokens"
        )
        if self._typed_executor_factory is not None:
            usage = (f"{total_output_tokens} output tokens" if output_usage_known
                     else "total output usage unavailable")
            verb = "Staged" if self._interactive else "Recorded"
            report = f"{stop_reason}. {verb} {turn_count} turn(s); {usage}."
        self._transcript.append(report)

        input_tokens = worker_input_total if self._interactive else (result.input_tokens if turn_count else None)
        self._result = MissionResult(
            session_id=self._session_id,
            chunk_id=self._chunk.chunk_id,
            goal=self._profile.goal,
            final_state=SessionState.COMPLETED.value,
            success=True,
            discarded=False,
            transcript=tuple(self._transcript),
            report=report,
            metrics={
                "turns_completed": turn_count,
                "output_tokens": total_output_tokens if output_usage_known else None,
                "input_tokens": input_tokens,
                **({"worker_sources": tuple(text_hash(t.text) for t in self._accepted_turns
                                            if t.role == Role.ASSISTANT)} if self._interactive else {}),
                "provider": last_provider,
                "model_id": last_model,
            },
        )

        self._set_state(SessionState.COMPLETED)
        self._emit_status_changed(SessionState.COMPLETED)
        self._emit(COMPLETED, {"report": report})
        log.info("Session completed: turns=%d tokens=%d  %s", turn_count, total_output_tokens, trace_fields())

    def _acknowledged_turn(
        self, adapter: TypedTurnExecutor, provider: str, number: int,
    ) -> tuple[SessionTurnResult, str]:
        """Dispatch typed history once and await the owner-thread save outcome."""
        model = adapter.dispatch_model_id
        identity: dict[str, object] = {
            "provider": provider, "model_id": model, "turn_number": number,
            "step": number, "total_steps": self._profile.max_auto_turns,
        }
        if self._interactive:
            identity.update(parent_id=self._chunk.parent_job_id, chunk_id=self._chunk.chunk_id)
        if not model:
            raise ValueError("Missing resolved Auto model")
        self._emit(TURN_STARTED, identity)
        preview: list[str] = []

        def on_chunk(chunk: str) -> None:
            chunk.encode("utf-8")
            preview.append(chunk)
            self._emit(OUTPUT_CHUNK, {**identity, "text": chunk, "streaming": True,
                                      "chunk_number": len(preview)})

        if self._cancel.is_set():
            return SessionTurnResult(success=False, cancelled=True), ""
        try:
            result = adapter.execute_typed(
                history=tuple(_dc_replace(turn) for turn in (*self._seed_turns, *self._accepted_turns)),
                objective=self._chunk.objective or self._profile.goal,
                on_chunk=on_chunk, stop_event=self._cancel,
            )
            if not isinstance(result, SessionTurnResult):
                raise ValueError("Missing terminal provider response")
            if (result.provider, result.model_id) != (provider, model):
                raise ValueError("Terminal response identity differs from dispatch")
        except Exception as exc:  # SDK boundary: preserve any already streamed, attributed partial.
            result = SessionTurnResult(
                success=False, provider=provider, model_id=model, complete=False,
                error=str(exc) or type(exc).__name__, metrics={"output_tokens_known": False},
            )
        # A custom typed executor may bypass the SDK adapters. Normalize before
        # publishing a terminal event or accumulating mission totals.
        inputs = measured_tokens(result.input_tokens)
        metrics = result.metrics if isinstance(result.metrics, dict) else {}
        outputs = measured_tokens(result.output_tokens) if metrics.get("output_tokens_known", True) is True else None
        if (not isinstance(result.metrics, dict) or not isinstance(result.error, str)
                or any(type(flag) is not bool for flag in (result.success, result.complete, result.cancelled))):
            result = _dc_replace(result, success=False, complete=False, cancelled=result.cancelled is True,
                                 error="Invalid terminal provider status")
        result = _dc_replace(result, input_tokens=inputs, output_tokens=outputs or 0,
                             metrics={**metrics, "output_tokens_known": outputs is not None})
        cancelled = result.cancelled or self._cancel.is_set()
        # An invalid body must still reach the owner for usage reconciliation.
        terminal_text = result.text if isinstance(result.text, str) and result.text.strip() else ""
        try:
            terminal_text.encode("utf-8")
        except UnicodeEncodeError:
            terminal_text = ""
        text = terminal_text or "".join(preview)
        error = result.error or ("Provider turn failed" if not result.success and not cancelled else "")
        if not terminal_text and not cancelled and not error:
            error = "Missing terminal provider text"
        complete = bool(result.complete and not cancelled and not error)
        payload = {
            **identity, "text": text, "output_tokens": result.output_tokens,
            "input_tokens": result.input_tokens, "finish_reason": result.finish_reason,
            "complete": complete, "error": error, "cancelled": cancelled,
            "output_tokens_known": result.metrics.get("output_tokens_known", True),
        }
        # A provider can bill for an empty answer. The owner still resolves the
        # usage receipt, without fabricating a blank transcript message.
        saved, stop = self._confirm_save(payload, number, provider)
        if saved and text.strip():
            self._accepted_turns.append(Turn(
                Speaker(provider), Role.ASSISTANT, text, token_count=result.output_tokens,
            ))
            self._transcript.append(text)
        if error and not cancelled:
            raise RuntimeError(error)
        if not complete:
            reason = f"Incomplete response ({result.finish_reason or 'interrupted'})"
            if self._interactive and not cancelled:
                raise RuntimeError(reason)
            return result, stop or reason
        if self._interactive:
            return result, stop
        markers = {"[[DONE]]", self._profile.stop_phrase.strip()} - {""}
        if any(line.strip() in markers for line in text.splitlines()):
            return result, stop or "Stop phrase reached"
        return result, stop

    def _confirm_save(
        self, payload: dict[str, object], number: int, provider: str,
    ) -> tuple[bool, str]:
        with self._save_condition:
            self._awaiting_save = (number, provider)
            self._save_outcome = None
            try:
                self._emit(TURN_COMPLETED, payload)
                received = self._save_condition.wait_for(
                    lambda: self._save_outcome is not None or (self._cancel.is_set() and not self._interactive),
                    timeout=_SAVE_ACK_TIMEOUT,
                )
                if not received:
                    raise RuntimeError("Turn save acknowledgement timed out; durable status unresolved")
                if self._save_outcome is None:
                    return False, "Stopped by operator"
                saved, reason = self._save_outcome
                if not saved:
                    raise RuntimeError(reason or "Required turn save failed")
                return True, reason
            finally:
                self._awaiting_save = None

    def _run_stub(self) -> None:
        """Stubbed simulation loop (Phase 1 preserved).

        Emits OUTPUT_CHUNK events with simulated text.
        Does NOT import Tkinter.  Does NOT call providers.
        """
        for step in range(_STUB_STEPS):
            # ── Check cancel ──────────────────────────────────
            if self._cancel.is_set():
                self._handle_cancel()
                return

            # ── Check interrupt ───────────────────────────────
            if self._interrupt.is_set():
                self._interrupt.clear()
                resumed = self._handle_interrupt()
                if not resumed:
                    # cancel_and_discard was called during pause
                    return

            # ── Simulated work step ───────────────────────────
            chunk_text = (
                f"[stub] Step {step + 1}/{_STUB_STEPS}: "
                f"processing '{self._chunk.title}'"
            )
            self._transcript.append(chunk_text)
            self._emit(OUTPUT_CHUNK, {
                "step": step + 1,
                "total_steps": _STUB_STEPS,
                "text": chunk_text,
            })
            time.sleep(_STUB_STEP_DELAY)

        # ── Normal completion ─────────────────────────────────
        self._set_state(SessionState.COMPLETING)
        self._emit_status_changed(SessionState.COMPLETING)

        report = (
            f"Completed {_STUB_STEPS} steps for chunk "
            f"'{self._chunk.chunk_id}'"
        )
        self._transcript.append(report)

        self._result = MissionResult(
            session_id=self._session_id,
            chunk_id=self._chunk.chunk_id,
            goal=self._profile.goal,
            final_state=SessionState.COMPLETED.value,
            success=True,
            discarded=False,
            transcript=tuple(self._transcript),
            report=report,
            metrics={"steps_completed": _STUB_STEPS},
        )

        self._set_state(SessionState.COMPLETED)
        self._emit_status_changed(SessionState.COMPLETED)
        self._emit(COMPLETED, {"report": report})

    def _compress_transcript_if_needed(self) -> None:
        """Apply sliding-window compression to the in-memory transcript.

        DEBT-06 (TDC-1 Phase 3): When max_transcript_depth > 0 and the
        transcript exceeds that threshold, trim the oldest entries and
        prepend a compression marker.  This bounds memory usage for
        long-running sessions without requiring a schema change — the
        persisted turns in SQLite are unaffected (committed individually
        via TURN_COMPLETED).

        The sliding window preserves the most recent entries so the
        provider always sees current context.  The system prompt is
        supplied separately via MissionProfile and is never in the
        transcript list.
        """
        depth = self._profile.max_transcript_depth
        if depth <= 0 or len(self._transcript) <= depth:
            return
        trimmed_count = len(self._transcript) - depth
        self._transcript[:] = self._transcript[-depth:]
        marker = f"[compressed: {trimmed_count} earlier transcript entries omitted]"
        self._transcript.insert(0, marker)
        log.info(
            "Transcript compressed: trimmed %d entries, depth now %d (limit %d)",
            trimmed_count, len(self._transcript), depth,
        )

    def _handle_cancel(self) -> None:
        """Terminate into DISCARDED state."""
        self._set_state(SessionState.CANCELLED)
        self._emit_status_changed(SessionState.CANCELLED)

        self._set_state(SessionState.DISCARDED)
        self._emit_status_changed(SessionState.DISCARDED)

        self._result = MissionResult(
            session_id=self._session_id,
            chunk_id=self._chunk.chunk_id,
            goal=self._profile.goal,
            final_state=SessionState.DISCARDED.value,
            success=False,
            discarded=True,
            transcript=tuple(self._transcript),
            report=("Bridge Auto stopped by operator." if self._typed_executor_factory is not None and not self._interactive
                    else "Session cancelled and discarded by operator."),
        )

    def _handle_interrupt(self) -> bool:
        """Handle cooperative interrupt — pause and wait for instruction.

        Returns True if the session should resume, False if cancelled
        during the pause.
        """
        self._set_state(SessionState.INTERRUPT_REQUESTED)
        self._emit_status_changed(SessionState.INTERRUPT_REQUESTED)

        self._set_state(SessionState.PAUSED_FOR_OPERATOR)
        self._emit_status_changed(SessionState.PAUSED_FOR_OPERATOR)

        # Wait for operator instruction or cancellation
        while True:
            if self._cancel.is_set():
                self._handle_cancel()
                return False

            try:
                instruction = self._instruction_box.get(timeout=_PAUSE_POLL_INTERVAL)
            except queue.Empty:
                continue

            # Instruction received — resume
            self._transcript.append(f"[operator] {instruction}")
            self._emit(INSTRUCTION_RECEIVED, {"instruction": instruction})

            self._set_state(SessionState.RESUMING)
            self._emit_status_changed(SessionState.RESUMING)

            self._set_state(SessionState.RUNNING)
            self._emit_status_changed(SessionState.RUNNING)
            return True
