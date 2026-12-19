"""
services/session_turn_adapter.py
────────────────────────────────
Concrete SessionTurnExecutor implementation for WorkerSession.

Phase 3 (D125): Thin adapter that wraps the existing provider creation
and generation path into the SessionTurnExecutor protocol.  Reuses
create_provider(), ModelCatalogService, compile_system_prompt(), and
BaseProvider.generate/generate_stream without reimplementing them.

beta.1.3: resolve_sampling() is now the exclusive source of truth for
sampling values in the production dispatch path.  The resolved numeric
values are injected into a dispatch-time ProviderConfig.  Provider
_sampling_kwargs() methods read temperature/top_p directly from the
dispatch config (BUG-007: deprecated effective_temperature()/
effective_top_p() helpers removed in TDC-1 Phase 2).

Rules:
- no Tkinter imports
- thread-safe — called from WorkerSession background thread
- snapshot-based — all config values captured at construction time
- does not own threads — called synchronously by the session
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import replace

from core.logging_config import get_logger
from core.measurements import measured_tokens
from core.memory_cells import compile_system_prompt
from core.provider_contract import TaskPacket
from core.session_executor import SessionTurnResult
from core.trace_context import trace_fields
from core.types import (
    ProviderConfig,
    ProviderName,
    Role,
    SecretStr,
    Speaker,
    Turn,
)
from providers.base import MAX_CONTEXT_TURNS, BaseProvider
from providers.model_catalog import ModelCatalogService, ModelOption
from providers.registry import create_provider, get_profile_registry
from services.provider_history import eligible_history
from services.sampling_resolver import resolve_sampling

log = get_logger("session_turn_adapter")

_CATALOG = ModelCatalogService()


class ProviderTurnAdapter:
    """Executes a single synchronous provider turn.

    Implements the SessionTurnExecutor protocol.  The parent constructs
    this adapter with a frozen config snapshot before handing it to
    WorkerSession.

    The adapter creates a fresh provider client on each call to avoid
    thread-safety hazards from reusing stateful SDK clients across
    invocations.
    """

    def __init__(
        self,
        *,
        provider_name: ProviderName,
        api_key: SecretStr,
        model_id: str,
        provider_config: ProviderConfig,
        max_output_tokens: int,
        context_turns: int,
        stream: bool,
        cell_ids: tuple[str, ...] = (),
        ollama_timeout_seconds: float = 360.0,
        seed_turns: tuple[Turn, ...] = (),
        profile_ids: tuple[str, ...] = (),
        system_prompt: str = "",
    ) -> None:
        self._provider_name = provider_name
        self._api_key = api_key
        self._requested_model_id = model_id
        self._system_prompt = system_prompt
        self._provider_config = provider_config
        self._max_output_tokens = max_output_tokens
        self._context_turns = context_turns
        self._stream = stream
        self._cell_ids = cell_ids
        self._ollama_timeout_seconds = ollama_timeout_seconds
        self._profile_ids = profile_ids
        # Typed seed: committed history from the continuity seam with
        # per-turn speaker identity preserved.  Consumed directly in
        # __call__ WITHOUT routing through _context_to_turns(), so
        # cross-provider speaker identity is never collapsed to the
        # default-assistant Speaker.OPENAI.
        self._seed_turns: tuple[Turn, ...] = tuple(seed_turns)
        self._profile_id = self._resolve_profile_id()
        profile = get_profile_registry().get_profile(self._profile_id) if self._profile_id else None
        self._model_id = profile.runtime_model_id if profile and profile.runtime_model_id else model_id
        self._model_option: ModelOption = _CATALOG.get_model_option(
            provider_name, self._model_id,
        )

    @property
    def requested_model_id(self) -> str:
        return self._requested_model_id

    @property
    def dispatch_model_id(self) -> str:
        """Model tag used for the wire request, sampling, usage and preflight."""
        return self._model_id

    def _resolve_dispatch_config(self) -> ProviderConfig:
        """Resolve symbolic sampling to numeric and build dispatch config.

        This is the exclusive production path for sampling values.
        Provider _sampling_kwargs() methods read temperature/top_p
        directly from the dispatch config built here.  The deprecated
        effective_temperature()/effective_top_p() helpers have been
        removed (BUG-007, TDC-1 Phase 2).
        """
        resolved = resolve_sampling(
            provider_id=self._provider_name.value,
            model_id=self._model_id,
            heat_level=self._provider_config.heat_level,
            top_p_level=self._provider_config.top_p_level,
        )

        # Part 3 — Telemetry: log full resolved state at dispatch seam
        log.info(
            "Sampling dispatch: provider=%s model=%s "
            "heat=%s top_p_level=%s → temp=%.2f top_p=%s "
            "clamped=%s clamp_reason=%s  %s",
            self._provider_name.value, self._model_id,
            resolved.heat_level.value, resolved.top_p_level.value,
            resolved.temperature if resolved.temperature is not None else 0.0,
            resolved.top_p,
            resolved.clamped, resolved.clamp_reason,
            trace_fields(),
        )

        # Build a dispatch-time ProviderConfig with resolved numerics.
        # temperature_enabled / top_p_enabled control whether providers
        # include the sampling parameter in their API requests.
        # Providers read these fields directly (BUG-007 removed the
        # deprecated effective_temperature()/effective_top_p() helpers).
        return replace(
            self._provider_config,
            temperature=resolved.temperature if resolved.temperature is not None else 0.5,
            top_p=resolved.top_p if resolved.top_p is not None else 1.0,
            temperature_enabled=resolved.temperature is not None,
            top_p_enabled=resolved.top_p is not None,
        )

    def __call__(
        self,
        *,
        system_prompt: str,
        transcript_context: tuple[str, ...],
        objective: str,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult:
        """Execute one provider turn synchronously."""
        transcript = list(eligible_history(self._seed_turns)) + _context_to_turns(transcript_context, allow_lossy=True)
        return self._dispatch(system_prompt, transcript, objective, on_chunk, stop_event, typed=False)

    def execute_typed(
        self,
        *,
        history: tuple[Turn, ...],
        objective: str,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult:
        """Execute with the worker-owned seed and accepted responses, without role inference."""
        history = eligible_history(history)
        if len(history) > MAX_CONTEXT_TURNS:
            return SessionTurnResult(
                success=False, provider=self._provider_name.value, model_id=self.dispatch_model_id,
                error=f"Bridge Auto history exceeds the {MAX_CONTEXT_TURNS}-turn provider limit",
                metrics={"output_tokens_known": False},
            )
        transcript = list(history)
        if self._provider_name in (ProviderName.OLLAMA, ProviderName.GEMINI):
            # These native chat formats group every assistant under a generic role.
            # Preserve the role while labelling its data at the wire boundary.
            transcript = [
                replace(turn, text=f"[{turn.speaker.value}] {turn.text}")
                if turn.role == Role.ASSISTANT else turn
                for turn in history
            ]
        return self._dispatch(self._system_prompt, transcript, objective, on_chunk, stop_event, typed=True)

    def _dispatch(
        self,
        system_prompt: str,
        transcript: list[Turn],
        objective: str,
        on_chunk: Callable[[str], None] | None,
        stop_event: threading.Event | None,
        *,
        typed: bool,
    ) -> SessionTurnResult:
        log.info("Dispatching %s/%s, stream=%s  %s",
                 self._provider_name.value, self._model_id, self._stream, trace_fields())
        client: BaseProvider | None = None
        try:
            client = create_provider(
                self._api_key, self._model_option,
                ollama_timeout_seconds=self._ollama_timeout_seconds,
            )
            dispatch_config = self._resolve_dispatch_config()
            # The planner selects a bounded seed for Auto. Preserve that seed and
            # every accepted turn throughout the run instead of silently sliding it.
            context_turns = max(1, len(transcript)) if typed else self._context_turns

            # Compile system prompt with memory cells if configured
            compiled = compile_system_prompt(
                provider=self._provider_name,
                base_system_prompt=system_prompt,
                objective=objective,
                selected_cell_ids=list(self._cell_ids),
            )
            final_system_prompt = compiled.system_prompt

            if self._supports_packet_api(client):
                packet = TaskPacket(
                    system_prompt=final_system_prompt,
                    model_id=self._model_id,
                    transcript=tuple(transcript),
                    objective=objective,
                    max_output_tokens=self._max_output_tokens,
                    context_turns=context_turns,
                    provider_config=dispatch_config,
                    stream=self._stream,
                    target_profile=self._profile_id,
                    metadata={"bridge_auto": True} if typed else {},
                )
                if self._stream:
                    result = self._execute_packet_stream(client, packet, on_chunk, stop_event)
                else:
                    result = self._execute_packet_sync(client, packet)
            elif self._stream:
                result = self._execute_stream(
                    client, final_system_prompt, transcript, objective, on_chunk, stop_event,
                    dispatch_config=dispatch_config, context_turns=context_turns, typed=typed,
                )
            else:
                result = self._execute_sync(
                    client, final_system_prompt, transcript, objective,
                    dispatch_config=dispatch_config, context_turns=context_turns,
                )

            if typed:
                # Provider SDKs expose different natural-stop values. A fallback
                # token estimate or an absent terminal signal cannot authorize
                # another paid turn.
                if not isinstance(result.text, str):
                    result = replace(result, success=False, text="", error="Malformed terminal content")
                reason = result.finish_reason if isinstance(result.finish_reason, str) else ""
                reason = reason.lower().removeprefix("finishreason.")
                measured = measured_tokens(client._last_output_tokens)
                result = replace(
                    result, input_tokens=measured_tokens(
                        result.input_tokens if result.input_tokens is not None else getattr(client, "_last_input_tokens", None)
                    ),
                    output_tokens=measured if measured is not None else 0,
                    complete=result.success and reason in {"stop", "end_turn", "stop_sequence"},
                    metrics={**result.metrics, "output_tokens_known": measured is not None},
                )
            else:
                # A late Stop may win after this return. Keep observed usage
                # distinct from preview lengths and display token estimates.
                result = replace(result, metrics={
                    **result.metrics,
                    "measured_input": measured_tokens(getattr(client, "_last_input_tokens", None)),
                    "measured_output": measured_tokens(getattr(client, "_last_output_tokens", None)),
                })
            return result

        except Exception as exc:  # DEBT-02: provider turn execution boundary
            log.error(
                "ProviderTurnAdapter failed (%s/%s): %s  %s",
                self._provider_name.value, self._model_id, exc, trace_fields(),
            )
            measured = measured_tokens(getattr(client, "_last_output_tokens", None))
            inputs = measured_tokens(getattr(client, "_last_input_tokens", None))
            return SessionTurnResult(
                success=False, complete=False, input_tokens=inputs, output_tokens=measured or 0,
                error=f"{type(exc).__name__}: {exc}",
                metrics={"output_tokens_known": measured is not None} if typed else {
                    "measured_input": inputs, "measured_output": measured,
                },
                provider=self._provider_name.value,
                model_id=self._model_id,
            )

    def _execute_stream(
        self,
        client: object,
        system_prompt: str,
        transcript: list[Turn],
        objective: str,
        on_chunk: Callable[[str], None] | None,
        stop_event: threading.Event | None,
        *,
        dispatch_config: ProviderConfig,
        context_turns: int,
        typed: bool,
    ) -> SessionTurnResult:
        """Streaming execution path with deep stop propagation."""
        assert isinstance(client, BaseProvider)

        full_text = ""
        token_count = 0
        done_event = threading.Event()

        # Use the session's cancel event if provided, else a local no-op
        effective_stop = stop_event or threading.Event()

        def _on_token(chunk: str) -> None:
            if on_chunk is not None and isinstance(chunk, str):
                on_chunk(chunk)

        def _on_done(text: str, tokens: int) -> None:
            nonlocal full_text, token_count
            full_text = text
            token_count = tokens
            done_event.set()

        try:
            client.generate_stream(
                model=self._model_id,
                system_prompt=system_prompt,
                transcript=transcript,
                objective=objective,
                max_output_tokens=self._max_output_tokens,
                context_turns=context_turns,
                provider_config=dispatch_config,
                on_token=_on_token,
                on_done=_on_done,
                stop_event=effective_stop,
            )
        except Exception as exc:  # DEBT-02: provider turn execution boundary
            # Cancellation fallback: if stop was set mid-stream and the
            # provider raised, treat as a clean cancellation not an error.
            if effective_stop.is_set():
                return SessionTurnResult(
                    success=False,
                    text=full_text,
                    output_tokens=token_count,
                    error="Cancelled mid-stream",
                    provider=self._provider_name.value,
                    model_id=self._model_id,
                    cancelled=True,
                )
            return SessionTurnResult(
                success=False,
                error=f"Stream failed: {type(exc).__name__}: {exc}",
                provider=self._provider_name.value,
                model_id=self._model_id,
            )

        # generate_stream is synchronous. After it returns no producer
        # remains to send a missing callback, including on cooperative Stop.
        done_fired = done_event.is_set()

        # B4 Hotfix (P2): Log raw finish state for diagnostics
        input_tok = getattr(client, "_last_input_tokens", None)
        finish_reason = getattr(client, "_last_finish_reason", None)
        log.info(
            "Stream terminal state: provider=%s model=%s done_fired=%s "
            "finish_reason=%s text_len=%d tokens=%d",
            self._provider_name.value, self._model_id,
            done_fired, finish_reason, len(full_text), token_count,
        )

        # Check if stop was set during the stream (cooperative break)
        if effective_stop.is_set():
            return SessionTurnResult(
                success=False,
                text=full_text,
                output_tokens=token_count,
                error="Cancelled mid-stream",
                provider=self._provider_name.value,
                model_id=self._model_id,
                cancelled=True,
            )

        # B4 Hotfix (P2): Fail-loud if done_event was never set.
        # The provider stream returned without calling on_done — this is
        # a terminal contract violation, not a silent success.
        if not done_fired:
            error_msg = (
                f"Stream completed without terminal signal "
                f"(provider={self._provider_name.value}, model={self._model_id}, "
                f"text_len={len(full_text)}, finish_reason={finish_reason})"
            )
            log.error("P2: %s", error_msg)
            # If we captured text, return it as a partial success so the
            # operator can see what was produced — but flag it as incomplete.
            if full_text.strip():
                return SessionTurnResult(
                    success=True,
                    text=full_text,
                    output_tokens=token_count,
                    input_tokens=input_tok,
                    provider=self._provider_name.value,
                    model_id=self._model_id,
                    finish_reason=finish_reason,
                    complete=False,
                    error=error_msg,
                )
            return SessionTurnResult(
                success=False,
                error=error_msg,
                provider=self._provider_name.value,
                model_id=self._model_id,
            )

        # BUG-002 fix: Only "length" indicates true truncation.
        is_complete = finish_reason not in ("length",) or not full_text

        return SessionTurnResult(
            success=True,
            text=full_text,
            output_tokens=token_count,
            input_tokens=input_tok,
            provider=self._provider_name.value,
            model_id=self._model_id,
            finish_reason=finish_reason,
            complete=is_complete,
        )

    # ── Packet dispatch helpers (Provider Contract Unification Sprint) ──

    @staticmethod
    def _supports_packet_api(client: object) -> bool:
        """Check if the provider implements execute_packet (not just the stub)."""
        if not isinstance(client, BaseProvider):
            return False
        # The default BaseProvider.execute_packet raises NotImplementedError.
        # Return True only if the concrete class overrides it.
        return type(client).execute_packet is not BaseProvider.execute_packet

    def _resolve_profile_id(self) -> str | None:
        """Resolve profile ID from config, if configured.

        Returns the first profile_id from provider_profiles that matches
        the current provider, or None if no match.
        """
        if not self._profile_ids:
            return None
        registry = get_profile_registry()
        for pid in self._profile_ids:
            profile = registry.get_profile(pid)
            if profile is not None and profile.provider_id == self._provider_name.value:
                return pid
        return None

    def _execute_packet_sync(
        self,
        client: object,
        packet: TaskPacket,
    ) -> SessionTurnResult:
        """Non-streaming packet dispatch path."""
        assert isinstance(client, BaseProvider)
        result = client.execute_packet(packet)

        is_complete = result.finish_reason != "length"

        return SessionTurnResult(
            success=True,
            text=result.text,
            output_tokens=result.output_tokens,
            input_tokens=result.input_tokens,
            provider=self._provider_name.value,
            model_id=packet.model_id,
            finish_reason=result.finish_reason,
            complete=is_complete,
        )

    def _execute_packet_stream(
        self,
        client: object,
        packet: TaskPacket,
        on_chunk: Callable[[str], None] | None,
        stop_event: threading.Event | None,
    ) -> SessionTurnResult:
        """Streaming packet dispatch path."""
        assert isinstance(client, BaseProvider)

        full_text = ""
        token_count = 0
        done_event = threading.Event()
        effective_stop = stop_event or threading.Event()

        def _on_token(chunk: str) -> None:
            if on_chunk is not None:
                on_chunk(chunk)

        def _on_done(text: str, tokens: int) -> None:
            nonlocal full_text, token_count
            full_text = text
            token_count = tokens
            done_event.set()

        try:
            client.execute_packet_stream(
                packet, _on_token, _on_done, effective_stop,
            )
        except Exception:  # DEBT-02: packet stream execution boundary
            if effective_stop.is_set():
                return SessionTurnResult(
                    success=False,
                    text=full_text,
                    output_tokens=token_count,
                    error="Cancelled mid-stream",
                    provider=self._provider_name.value,
                    model_id=packet.model_id,
                    cancelled=True,
                )
            raise

        if effective_stop.is_set() or not done_event.is_set():
            cancelled = effective_stop.is_set()
            return SessionTurnResult(
                success=False,
                text=full_text,
                output_tokens=token_count,
                error="Cancelled mid-stream" if cancelled else "Provider stream ended without completion",
                provider=self._provider_name.value,
                model_id=packet.model_id,
                cancelled=cancelled,
            )

        finish_reason = getattr(client, "_last_finish_reason", None)
        is_complete = finish_reason != "length"

        return SessionTurnResult(
            success=True,
            text=full_text,
            output_tokens=token_count,
            input_tokens=client._last_input_tokens,
            provider=self._provider_name.value,
            model_id=packet.model_id,
            finish_reason=finish_reason,
            complete=is_complete,
        )

    # ── Legacy dispatch helpers ──────────────────────────────────

    def _execute_sync(
        self,
        client: object,
        system_prompt: str,
        transcript: list[Turn],
        objective: str,
        *,
        dispatch_config: ProviderConfig,
        context_turns: int,
    ) -> SessionTurnResult:
        """Non-streaming execution path."""
        assert isinstance(client, BaseProvider)

        text, tokens = client.generate(
            model=self._model_id,
            system_prompt=system_prompt,
            transcript=transcript,
            objective=objective,
            max_output_tokens=self._max_output_tokens,
            context_turns=context_turns,
            provider_config=dispatch_config,
        )

        input_tok = getattr(client, "_last_input_tokens", None)
        finish_reason = getattr(client, "_last_finish_reason", None)
        is_complete = finish_reason not in ("length",) or not text

        return SessionTurnResult(
            success=True,
            text=text,
            output_tokens=tokens,
            input_tokens=input_tok,
            provider=self._provider_name.value,
            model_id=self._model_id,
            finish_reason=finish_reason,
            complete=is_complete,
        )


def adapt_typed(turns: tuple[Turn, ...]) -> list[Turn]:
    """Typed adapter entry point for the continuity-critical seam.

    Consumes a tuple of typed Turn records directly and produces the
    same downstream provider context shape (``list[Turn]``) as
    ``_context_to_turns()`` — but WITHOUT any role inference or
    speaker-identity collapse.  Per-turn speaker identity is preserved
    byte-for-byte from the input.

    Callers on the manual-send continuity path MUST use this function
    (or pass seed_turns= to ProviderTurnAdapter) instead of
    ``_context_to_turns()``.
    """
    return list(turns)


def _context_to_turns(
    context: tuple[str, ...],
    *,
    allow_lossy: bool = False,
) -> list[Turn]:
    """Reconstruct Turn objects from transcript context strings.

    Parses role markers from the text when present:
    - Lines starting with '[user]' or '[operator]' -> USER role
    - Lines starting with '[error]' or '[system]' -> SYSTEM role
    - Lines starting with '[operator seed]' -> USER role
    - All other lines -> ASSISTANT role (provider output)

    Empty context returns an empty list.

    LOSSY: this path collapses every unmarked assistant line to
    ``Speaker.OPENAI`` regardless of the originating provider.  This
    is a known speaker-identity-collapse seam.  Continuity-critical
    callers (e.g., manual-send seeding) must NOT use this function —
    use ``adapt_typed()`` with typed Turn records instead.

    ``allow_lossy`` is a fail-loud guard.  Callers must pass
    ``allow_lossy=True`` to explicitly acknowledge the speaker-
    identity-collapse seam.  The default is fail-loud to prevent
    silent speaker collapse on the continuity path.
    """
    if not allow_lossy:
        raise RuntimeError(
            "_context_to_turns() is a lossy string-parsing seam that "
            "collapses every unmarked assistant line to Speaker.OPENAI. "
            "Callers on the continuity-critical path must use "
            "adapt_typed() with typed Turn records instead.  "
            "Non-continuity callers that have explicitly reasoned about "
            "the speaker-collapse behavior may pass allow_lossy=True."
        )
    turns: list[Turn] = []
    for text in context:
        if not text.strip():
            continue
        lower = text.strip().lower()
        if lower.startswith(("[user]", "[operator]", "[operator seed]")):
            turns.append(Turn(speaker=Speaker.USER, role=Role.USER, text=text))
        elif lower.startswith(("[error]", "[system]")):
            turns.append(Turn(speaker=Speaker.SYSTEM, role=Role.SYSTEM, text=text))
        else:
            # Default: treat as assistant output (the majority of transcript entries)
            turns.append(Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text=text))
    return turns
