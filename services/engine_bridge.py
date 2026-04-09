from __future__ import annotations

import queue
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import cast

from core.execution_plan import StopReason
from core.logging_config import get_logger
from core.templating import resolve_prompt_variables
from core.trace_context import trace_fields
from core.types import (
    ErrorMessage,
    ProgramSettings,
    ProviderName,
    ResultMessage,
    StreamChunkMessage,
    StreamDoneMessage,
    WorkerMessage,
)
from services.conversation_service import ConversationService
from services.loop_engine import TurnExecutionResult, TurnMetrics, TurnRequest
from services.orchestrator import OrchestratorConfig, TurnPolicy

log = get_logger("engine_bridge")


@dataclass(frozen=True, slots=True)
class UsageSnapshot:
    """Provider-neutral normalized usage data.

    Constructed at the bridge level from raw provider queue messages.
    All fields are optional because providers may report partial usage
    or omit it entirely (e.g. streaming, partial failures).
    """

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


def resolve_prompt_config_for_request(
    cfg: ProgramSettings,
    provider_name: ProviderName,
    *,
    clipboard_text: str | None = None,
) -> ProgramSettings:
    """Return a per-request config snapshot with dynamic variables resolved.

    The underlying UI state remains unchanged. Only the request-bound config
    copy is modified so substitutions happen immediately before provider
    execution.
    """
    log.debug("resolve_prompt_config: provider=%s objective_len=%d  %s", provider_name.value, len(cfg.objective), trace_fields())
    resolved_objective = resolve_prompt_variables(
        cfg.objective,
        clipboard_text=clipboard_text,
    )
    resolved_system_prompt = resolve_prompt_variables(
        cfg.system_prompt_for(provider_name),
        clipboard_text=clipboard_text,
    )

    current_prompt = cfg.system_prompt_for(provider_name)

    if resolved_objective == cfg.objective and resolved_system_prompt == current_prompt:
        return cfg

    if provider_name == ProviderName.OPENAI:
        return replace(cfg, objective=resolved_objective, openai_system_prompt=resolved_system_prompt)
    if provider_name == ProviderName.ANTHROPIC:
        return replace(cfg, objective=resolved_objective, anthropic_system_prompt=resolved_system_prompt)
    return replace(cfg, objective=resolved_objective, gemini_system_prompt=resolved_system_prompt)


class EngineTurnExecutor:
    """Bridge LoopEngine's synchronous executor protocol to ConversationService."""

    def __init__(
        self,
        conversation_service: ConversationService,
        config_getter: Callable[[], ProgramSettings],
        orchestrator_config_getter: Callable[[], OrchestratorConfig],
        cancel_requested: Callable[[], bool] | None = None,
        consensus_tracker: Callable[[str, bool], bool] | None = None,
        clipboard_text_getter: Callable[[], str | None] | None = None,
    ) -> None:
        self._conversation_service = conversation_service
        self._config_getter = config_getter
        self._orchestrator_config_getter = orchestrator_config_getter
        self._cancel_requested = cancel_requested or (lambda: False)
        self._consensus_tracker = consensus_tracker
        self._clipboard_text_getter = clipboard_text_getter or (lambda: None)
        self._stream_callback: Callable[[str, int, str], None] | None = None

    def set_stream_callback(
        self,
        callback: Callable[[str, int, str], None] | None,
    ) -> None:
        self._stream_callback = callback

    def __call__(self, request: TurnRequest) -> TurnExecutionResult:
        log.debug("execute_turn: provider=%s turn=%d background=%s  %s", request.provider, request.turn_number, request.background_turn, trace_fields())
        started_at = time.monotonic()
        result_queue: queue.Queue[WorkerMessage] = queue.Queue()
        provider = request.provider
        turn_number = request.turn_number
        background_turn = request.background_turn

        try:
            provider_name = ProviderName(provider)
        except ValueError:
            return TurnExecutionResult(
                success=False,
                retryable=False,
                metrics=TurnMetrics(
                    provider=provider,
                    turn_number=turn_number,
                    success=False,
                    latency_ms=0,
                    token_count=None,
                    estimated_cost_usd=None,
                    error_message=f"Unknown provider: {provider}",
                ),
            )

        if self._cancel_requested():
            return TurnExecutionResult(
                success=False,
                stop_requested=True,
                metrics=self._metrics(
                    provider=provider_name.value,
                    turn_number=turn_number,
                    success=False,
                    started_at=started_at,
                    stop_reason=StopReason.MANUAL_HALT.value,
                ),
            )

        cfg = self._config_getter()
        resolved_cfg = resolve_prompt_config_for_request(
            cfg,
            provider_name,
            clipboard_text=self._safe_clipboard_text(),
        )
        orch = self._orchestrator_config_getter()
        try:
            resolved_model_id: str | None = resolved_cfg.model_for(provider_name)
        except (ValueError, AttributeError):  # config may lack provider entry
            resolved_model_id = None
        self._conversation_service.request_turn(
            provider_name,
            resolved_cfg,
            result_queue,
            orch=orch,
            background_turn=background_turn,
            purpose=request.purpose,
        )

        deadline = started_at + 300.0
        while True:
            if self._cancel_requested():
                return TurnExecutionResult(
                    success=False,
                    stop_requested=True,
                    metrics=self._metrics(
                        provider=provider_name.value,
                        turn_number=turn_number,
                        success=False,
                        started_at=started_at,
                        stop_reason=StopReason.MANUAL_HALT.value,
                    ),
                )

            timeout = min(0.1, max(0.0, deadline - time.monotonic()))
            if timeout == 0.0:
                return TurnExecutionResult(
                    success=False,
                    retryable=True,
                    retry_cause="timeout",
                    metrics=self._metrics(
                        provider=provider_name.value,
                        turn_number=turn_number,
                        success=False,
                        started_at=started_at,
                        error_message="Turn timed out after 300 seconds.",
                    ),
                )

            try:
                msg = result_queue.get(timeout=timeout)
            except queue.Empty:
                continue

            msg_type = msg["type"]
            if msg_type == "stream_chunk":
                chunk_payload = cast(StreamChunkMessage, msg)
                if self._stream_callback is not None and not self._cancel_requested():
                    self._stream_callback(provider_name.value, turn_number, chunk_payload["chunk"])
                continue

            if msg_type in ("result", "stream_done"):
                payload = cast(ResultMessage | StreamDoneMessage, msg)
                token_count = int(payload["token_count"])
                text = str(payload["text"])
                if self._cancel_requested():
                    return TurnExecutionResult(
                        success=False,
                        stop_requested=True,
                        metrics=self._metrics(
                            provider=provider_name.value,
                            turn_number=turn_number,
                            success=False,
                            started_at=started_at,
                            token_count=token_count,
                            stop_reason=StopReason.MANUAL_HALT.value,
                        ),
                    )
                # Background turns skip transcript commit — payload goes
                # back to the engine without side effects.
                if not background_turn:
                    if msg_type == "stream_done":
                        self._conversation_service.finalize_stream_turn(provider_name, text, token_count)
                    else:
                        self._conversation_service.commit_result_turn(provider_name, text, token_count)
                stop_phrase = cfg.stop_phrase.strip()
                stop_phrase_detected = bool(stop_phrase and stop_phrase in text)
                halt_reason: StopReason | None = None
                if stop_phrase_detected and (
                    orch.turn_policy == TurnPolicy.SINGLE
                    or (
                        self._consensus_tracker is not None
                        and self._consensus_tracker(provider_name.value, True)
                    )
                ):
                    halt_reason = StopReason.COMPLETED
                stop_reason = "stop_phrase" if halt_reason is not None else None
                input_tok: int | None = payload.get("input_token_count")
                usage = UsageSnapshot(
                    input_tokens=input_tok,
                    output_tokens=token_count,
                    total_tokens=(input_tok or 0) + token_count,
                )
                return TurnExecutionResult(
                    success=True,
                    halt_reason=halt_reason,
                    stop_phrase_detected=stop_phrase_detected,
                    payload_text=text,
                    metrics=self._metrics(
                        provider=provider_name.value,
                        turn_number=turn_number,
                        success=True,
                        started_at=started_at,
                        token_count=token_count,
                        stop_reason=stop_reason,
                        usage=usage,
                        model_id=resolved_model_id,
                    ),
                )

            error_payload = cast(ErrorMessage, msg)
            error_message = str(error_payload["error"])
            if self._cancel_requested():
                return TurnExecutionResult(
                    success=False,
                    stop_requested=True,
                    metrics=self._metrics(
                        provider=provider_name.value,
                        turn_number=turn_number,
                        success=False,
                        started_at=started_at,
                        stop_reason=StopReason.MANUAL_HALT.value,
                    ),
                )
            return TurnExecutionResult(
                success=False,
                retryable=True,
                retry_cause="error",
                metrics=self._metrics(
                    provider=provider_name.value,
                    turn_number=turn_number,
                    success=False,
                    started_at=started_at,
                    error_message=error_message,
                ),
            )

    def _safe_clipboard_text(self) -> str | None:
        try:
            return self._clipboard_text_getter()
        except Exception:  # Tkinter clipboard — TclError or OS-level errors
            return None

    def _metrics(
        self,
        *,
        provider: str,
        turn_number: int,
        success: bool,
        started_at: float,
        token_count: int | None = None,
        stop_reason: str | None = None,
        error_message: str | None = None,
        usage: UsageSnapshot | None = None,
        model_id: str | None = None,
    ) -> TurnMetrics:
        latency_ms = max(0, int((time.monotonic() - started_at) * 1000))
        return TurnMetrics(
            provider=provider,
            turn_number=turn_number,
            success=success,
            latency_ms=latency_ms,
            token_count=token_count,
            estimated_cost_usd=None,
            stop_reason=stop_reason,
            error_message=error_message,
            input_tokens=usage.input_tokens if usage else None,
            output_tokens=usage.output_tokens if usage else None,
            model_id=model_id,
        )
