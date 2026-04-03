"""
services/loop_engine.py
───────────────────────
DEPRECATED (D131): LoopEngine is deprecated. Use WorkerSession.

The LoopEngine was the original headless loop engine for ATTICUS execution
plans.  As of D131, all execution flows (including Bridge Auto) route
through WorkerSession.  This module is retained for compatibility but
guarded against accidental invocation.

If this module is invoked at runtime, it raises RuntimeError to prevent
silent fallback to the legacy execution path.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol, runtime_checkable

from core.execution_plan import (
    ExecutionPlan,
    RoutingMode,
    RunState,
    StopReason,
)
from core.logging_config import get_logger

log = get_logger("loop_engine")


@dataclass(frozen=True, slots=True)
class TurnMetrics:
    """Per-turn telemetry published by the loop engine.

    ``token_count`` is retained for backward compatibility; new consumers
    should prefer ``input_tokens`` / ``output_tokens`` when available.
    """

    provider: str
    turn_number: int
    success: bool
    latency_ms: int
    token_count: int | None
    estimated_cost_usd: float | None
    stop_reason: str | None = None
    error_message: str | None = None
    retry_count: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    model_id: str | None = None


@dataclass(frozen=True, slots=True)
class TurnRequest:
    """Structured request for a single turn execution.

    ``background_turn`` controls side-effect isolation:
    - False (default): normal visible turn — stream chunks, transcript commit,
      and UI notifications all proceed.
    - True: silent execution — the provider runs and a payload is returned to
      the engine, but **no** stream chunks, transcript commits, or UI-facing
      messages are emitted.

    ``purpose`` is a human-readable label used for logging / diagnostics.
    """

    provider: str
    turn_number: int
    background_turn: bool = False
    purpose: str = "normal"  # "normal" | "compression" | "analysis"


@dataclass(frozen=True, slots=True)
class TurnExecutionResult:
    """Normalized result payload returned from a turn executor."""

    success: bool
    stop_requested: bool = False
    halt_reason: StopReason | None = None
    stop_phrase_detected: bool = False
    metrics: TurnMetrics | None = None
    retryable: bool = False
    retry_cause: str | None = None
    payload_text: str | None = None


class TurnExecutor(Protocol):
    """Protocol for the function that actually executes a provider turn."""

    def __call__(self, request: TurnRequest) -> TurnExecutionResult | bool: ...


@runtime_checkable
class StreamCallbackBindable(Protocol):
    """Optional protocol for executors that can emit partial stream chunks."""

    def set_stream_callback(
        self,
        callback: Callable[[str, int, str], None] | None,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class TranscriptMutation:
    """Describes a transcript replacement operation.

    The engine constructs this after a successful background compression
    turn and fires ``on_mutation_requested`` so the subscriber (typically
    the UI layer or the bridge) can apply it to ConversationService
    without the engine knowing about ConversationService directly.
    """

    summary_text: str
    preserve_prefix_turns: int = 0
    preserve_suffix_turns: int = 0
    reason: str = "compression"


@dataclass(slots=True)
class EngineCallbacks:
    """Lifecycle callbacks invoked by the LoopEngine.

    All callbacks are invoked from the engine's background thread.
    UI consumers must marshal to the main thread via ``after()``.
    """

    on_turn_start: Callable[[str, int], None] | None = None
    on_turn_complete: Callable[[str, int], None] | None = None
    on_run_halted: Callable[[StopReason], None] | None = None
    on_state_changed: Callable[[RunState], None] | None = None
    on_turn_metrics: Callable[[TurnMetrics], None] | None = None
    on_turn_stream: Callable[[str, int, str], None] | None = None
    on_mutation_requested: Callable[[TranscriptMutation], None] | None = None


class LoopEngine:
    """Headless execution engine for ATTICUS orchestration plans."""

    def __init__(
        self,
        plan: ExecutionPlan,
        executor: TurnExecutor,
        callbacks: EngineCallbacks | None = None,
    ) -> None:
        self._state = RunState(plan=plan)
        self._executor = executor
        self._callbacks = callbacks or EngineCallbacks()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        if isinstance(executor, StreamCallbackBindable):
            executor.set_stream_callback(self._callbacks.on_turn_stream)

    @property
    def state(self) -> RunState:
        return self._state

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        raise RuntimeError(
            "LoopEngine is deprecated (D131). Use WorkerSession for all execution."
        )

    def request_stop(self) -> None:
        self._stop_event.set()

    def set_participant_index(self, index: int) -> None:
        with self._lock:
            if self._state.plan.participant_order:
                self._state.current_participant_index = index % len(
                    self._state.plan.participant_order
                )

    def _run_loop(self) -> None:
        from services.branching import (
            TurnOutcome,
            evaluate_branch_rules,
            extract_structured_data,
        )

        state = self._state
        fallback_used = False
        log.info(
            "LoopEngine started: plan=%s, routing=%s, participants=%s",
            state.plan.plan_id,
            state.plan.routing_mode.value,
            state.plan.participant_order,
        )

        try:
            if not state.plan.participant_order:
                state.halt(StopReason.NO_PARTICIPANTS)
                self._notify_halted(StopReason.NO_PARTICIPANTS)
                return

            while not self._stop_event.is_set():
                reason = state.should_stop()
                if reason is not None:
                    state.halt(reason)
                    self._notify_halted(reason)
                    return

                # forced_next_provider is consumed (cleared) inside next_provider()
                provider = state.next_provider()
                if provider is None:
                    state.halt(StopReason.NO_PARTICIPANTS)
                    self._notify_halted(StopReason.NO_PARTICIPANTS)
                    return

                turn_num = state.current_turn_count + 1
                comp_policy = state.plan.compression_policy
                if (
                    comp_policy is not None
                    and state.current_turn_count > 0
                    and state.current_turn_count % comp_policy.interval_turns == 0
                ):
                    log.info(
                        "Compression interval reached (turn %d); executing background compression via %s",
                        state.current_turn_count,
                        comp_policy.compressor_provider,
                    )
                    try:
                        comp_request = TurnRequest(
                            provider=comp_policy.compressor_provider,
                            turn_number=turn_num,
                            background_turn=True,
                            purpose="compression",
                        )
                        raw_comp_result = self._executor(comp_request)
                        comp_result = self._normalize_result(raw_comp_result)
                        if comp_result.success and comp_result.payload_text:
                            log.info(
                                "Background compression turn succeeded (payload_text length=%d)",
                                len(comp_result.payload_text),
                            )
                            if not self._stop_event.is_set():
                                mutation = TranscriptMutation(
                                    summary_text=comp_result.payload_text,
                                    preserve_prefix_turns=comp_policy.preserve_prefix_turns,
                                    preserve_suffix_turns=comp_policy.preserve_suffix_turns,
                                    reason="compression",
                                )
                                if self._callbacks.on_mutation_requested:
                                    self._callbacks.on_mutation_requested(mutation)
                        elif not comp_result.success:
                            log.warning("Background compression turn failed; continuing without compression")
                        else:
                            log.warning("Background compression turn returned empty payload; skipping mutation")
                    except Exception as exc:  # DEBT-02: deprecated engine thread boundary
                        log.warning("Compression turn raised: %s; continuing without compression", exc)

                attempt_index = 0
                while True:
                    if self._callbacks.on_turn_start:
                        self._callbacks.on_turn_start(provider, turn_num)
                    try:
                        request = TurnRequest(
                            provider=provider,
                            turn_number=turn_num,
                        )
                        raw_result = self._executor(request)
                    except Exception as exc:  # DEBT-02: deprecated engine thread boundary
                        log.error("Turn executor failed: %s", exc)
                        state.halt(StopReason.ERROR)
                        self._notify_halted(StopReason.ERROR)
                        return

                    result = self._normalize_result(raw_result)
                    metrics = self._with_retry_count(result.metrics, attempt_index)

                    if result.stop_requested or self._stop_event.is_set():
                        self._emit_metrics(self._with_stop_reason(metrics, StopReason.MANUAL_HALT))
                        state.halt(StopReason.MANUAL_HALT)
                        self._notify_halted(StopReason.MANUAL_HALT)
                        return

                    if result.success:
                        self._emit_metrics(self._with_stop_reason(metrics, result.halt_reason))
                        state.advance()
                        fallback_used = False
                        if self._callbacks.on_turn_complete:
                            self._callbacks.on_turn_complete(provider, turn_num)
                        if self._callbacks.on_state_changed:
                            self._callbacks.on_state_changed(state)
                        if result.halt_reason is not None:
                            state.halt(result.halt_reason)
                            self._notify_halted(result.halt_reason)
                            return
                        if state.plan.routing_mode in (RoutingMode.SINGLE, RoutingMode.MANUAL):
                            state.halt(StopReason.COMPLETED)
                            self._notify_halted(StopReason.COMPLETED)
                            return

                        # ── Branch evaluation ────────────────────────────
                        if state.plan.branch_rules:
                            outcome = TurnOutcome(
                                text=result.payload_text or "",
                                structured_data=extract_structured_data(result.payload_text or ""),
                                metrics=metrics,
                            )
                            branch_target = evaluate_branch_rules(
                                state.plan.branch_rules, outcome, provider,
                            )
                            if branch_target is not None:
                                state.forced_next_provider = branch_target
                                log.info(
                                    "Branch override set: next provider forced to %s",
                                    branch_target,
                                )

                        break

                    self._emit_metrics(metrics)
                    if self._should_retry(result, attempt_index):
                        attempt_index += 1
                        continue

                    fallback_policy = state.plan.fallback_policy
                    fallback_provider = (
                        fallback_policy.fallback_provider if fallback_policy is not None else None
                    )
                    if fallback_provider and not fallback_used:
                        fallback_used = True
                        state.forced_next_provider = fallback_provider
                        if self._callbacks.on_state_changed:
                            self._callbacks.on_state_changed(state)
                        break

                    state.halt(StopReason.ERROR)
                    self._notify_halted(StopReason.ERROR)
                    return

            if not state.is_halted:
                state.halt(StopReason.MANUAL_HALT)
                self._notify_halted(StopReason.MANUAL_HALT)

        except Exception as exc:  # DEBT-02: deprecated engine thread boundary
            log.error("LoopEngine crashed: %s", exc)
            state.halt(StopReason.ERROR)
            self._notify_halted(StopReason.ERROR)

    def _notify_halted(self, reason: StopReason) -> None:
        log.info("LoopEngine halted: %s", reason.value)
        if self._callbacks.on_run_halted:
            self._callbacks.on_run_halted(reason)

    def _emit_metrics(self, metrics: TurnMetrics | None) -> None:
        if metrics is not None and self._callbacks.on_turn_metrics is not None:
            self._callbacks.on_turn_metrics(metrics)

    def _should_retry(self, result: TurnExecutionResult, attempt_index: int) -> bool:
        policy = self._state.plan.retry_policy
        if policy is None or not result.retryable:
            return False
        if policy.max_attempts <= 1 or attempt_index + 1 >= policy.max_attempts:
            return False
        if result.retry_cause == "timeout":
            return policy.retry_on_timeout
        if result.retry_cause == "error":
            return policy.retry_on_error
        return False

    @staticmethod
    def _normalize_result(raw_result: TurnExecutionResult | bool) -> TurnExecutionResult:
        if isinstance(raw_result, TurnExecutionResult):
            return raw_result
        return TurnExecutionResult(success=raw_result)

    @staticmethod
    def _with_stop_reason(
        metrics: TurnMetrics | None,
        stop_reason: StopReason | None,
    ) -> TurnMetrics | None:
        if metrics is None or stop_reason is None or metrics.stop_reason is not None:
            return metrics
        return replace(metrics, stop_reason=stop_reason.value)

    @staticmethod
    def _with_retry_count(metrics: TurnMetrics | None, retry_count: int) -> TurnMetrics | None:
        if metrics is None or metrics.retry_count == retry_count:
            return metrics
        return replace(metrics, retry_count=retry_count)
