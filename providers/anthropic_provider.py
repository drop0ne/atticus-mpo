"""
providers/anthropic_provider.py
────────────────────────────────
Anthropic Messages API adapter family for Atticus v4.

This adapter family intentionally builds sparse request payloads so unsupported
fields are omitted instead of being sent as nulls or placeholder values.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

try:
    import anthropic
    from anthropic import AuthenticationError as _AntAuthErr
    from anthropic import RateLimitError as _AntRateLimitErr

    _ANTHROPIC_AVAILABLE = True
except ImportError:  # pragma: no cover
    anthropic = None  # type: ignore[assignment]
    _AntAuthErr = Exception  # type: ignore[assignment,misc]
    _AntRateLimitErr = Exception  # type: ignore[assignment,misc]
    _ANTHROPIC_AVAILABLE = False

from core.errors import ProviderAuthError, ProviderError, ProviderRateLimitError
from core.logging_config import get_logger
from core.trace_context import trace_fields
from core.types import ProviderConfig, Turn
from providers.base import BaseProvider, build_provider_prompt

log = get_logger("anthropic_provider")


def _is_legacy_family(model: str) -> bool:
    normalized = model.strip().lower()
    return normalized.startswith(("claude-2", "claude-instant"))


def _needs_top_p_guard(model: str) -> bool:
    return not _is_legacy_family(model)


class AnthropicBaseProvider(BaseProvider):
    def __init__(self, api_key: str) -> None:
        if not _ANTHROPIC_AVAILABLE:
            raise ProviderError("anthropic package not installed. Run: pip install anthropic")
        self._client = anthropic.Anthropic(api_key=api_key)

    def _sampling_kwargs(
        self,
        model: str,
        provider_config: ProviderConfig,
    ) -> dict[str, float]:
        raise NotImplementedError

    def _build_request(
        self,
        *,
        model: str,
        system_prompt: str,
        prompt: str,
        max_output_tokens: int,
        provider_config: ProviderConfig,
    ) -> dict[str, Any]:
        request: dict[str, Any] = {
            "model": model,
            "max_tokens": max_output_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system_prompt.strip():
            request["system"] = system_prompt
        request.update(self._sampling_kwargs(model, provider_config))
        return request

    def generate(
        self,
        *,
        model: str,
        system_prompt: str,
        transcript: list[Turn],
        objective: str,
        max_output_tokens: int,
        context_turns: int,
        provider_config: ProviderConfig,
    ) -> tuple[str, int]:
        log.debug("generate: model=%s max_tokens=%d  %s", model, max_output_tokens, trace_fields())
        prompt = build_provider_prompt(
            provider_name="Claude",
            transcript=transcript,
            objective=objective,
            context_turns=context_turns,
        )
        try:
            request = self._build_request(
                model=model,
                system_prompt=system_prompt,
                prompt=prompt,
                max_output_tokens=max_output_tokens,
                provider_config=provider_config,
            )
            message = self._client.messages.create(**request)
        except Exception as exc:  # DEBT-02: provider SDK boundary — classified via _classify()
            raise _classify(exc) from exc

        text = "".join(
            getattr(block, "text", "")
            for block in (message.content or [])
            if getattr(block, "type", "") == "text"
        ).strip()
        self._last_output_tokens = getattr(getattr(message, "usage", None), "output_tokens", None)
        tokens = (
            getattr(getattr(message, "usage", None), "output_tokens", 0)
            or max(1, len(text) // 4)
        )
        self._last_input_tokens = getattr(getattr(message, "usage", None), "input_tokens", None)
        self._last_finish_reason = getattr(message, "stop_reason", None)
        log.debug("Anthropic generate: %d tokens, model=%s, finish_reason=%s", tokens, model, self._last_finish_reason)
        if not text:
            raise ProviderError("Anthropic returned no text output.")
        return text, tokens

    def generate_stream(
        self,
        *,
        model: str,
        system_prompt: str,
        transcript: list[Turn],
        objective: str,
        max_output_tokens: int,
        context_turns: int,
        provider_config: ProviderConfig,
        on_token: Callable[[str], None],
        on_done: Callable[[str, int], None],
        stop_event: threading.Event,
    ) -> None:
        log.debug("generate_stream: model=%s  %s", model, trace_fields())
        prompt = build_provider_prompt(
            provider_name="Claude",
            transcript=transcript,
            objective=objective,
            context_turns=context_turns,
        )
        try:
            request = self._build_request(
                model=model,
                system_prompt=system_prompt,
                prompt=prompt,
                max_output_tokens=max_output_tokens,
                provider_config=provider_config,
            )
            stream_ctx = self._client.messages.stream(**request)

            with stream_ctx as stream:
                full: list[str] = []
                for chunk in stream.text_stream:
                    if stop_event.is_set():
                        log.info("Anthropic stream cancelled by stop_event")
                        break
                    full.append(chunk)
                    on_token(chunk)
                full_text = "".join(full).strip()
                try:
                    final_msg = stream.get_final_message()
                    self._last_output_tokens = getattr(getattr(final_msg, "usage", None), "output_tokens", None)
                    tokens = getattr(getattr(final_msg, "usage", None), "output_tokens", 0) or 0
                    self._last_input_tokens = getattr(getattr(final_msg, "usage", None), "input_tokens", None)
                    self._last_finish_reason = getattr(final_msg, "stop_reason", None)
                except Exception:  # DEBT-02: Anthropic SDK stream finalization — may raise arbitrary SDK errors
                    tokens = 0
                    self._last_input_tokens = None
                    self._last_finish_reason = None
                token_count = tokens or max(1, len(full_text) // 4)
        except Exception as exc:  # DEBT-02: provider SDK boundary — classified via _classify()
            raise _classify(exc) from exc

        log.debug("Anthropic stream done: %d tokens", token_count)
        on_done(full_text, token_count)


class AnthropicGuardedProvider(AnthropicBaseProvider):
    def _sampling_kwargs(
        self,
        model: str,
        provider_config: ProviderConfig,
    ) -> dict[str, float]:
        kwargs: dict[str, float] = {}
        temperature = provider_config.temperature if provider_config.temperature_enabled else None
        top_p = provider_config.top_p if provider_config.top_p_enabled else None
        if temperature is not None and top_p is not None:
            log.info("Anthropic model %s rejects temperature + top_p; omitting top_p", model)
            top_p = None
        if temperature is not None:
            kwargs["temperature"] = temperature
        if top_p is not None:
            kwargs["top_p"] = top_p
        return kwargs


class AnthropicLegacyProvider(AnthropicBaseProvider):
    def _sampling_kwargs(
        self,
        model: str,
        provider_config: ProviderConfig,
    ) -> dict[str, float]:
        kwargs: dict[str, float] = {}
        temperature = provider_config.temperature if provider_config.temperature_enabled else None
        top_p = provider_config.top_p if provider_config.top_p_enabled else None
        if temperature is not None:
            kwargs["temperature"] = temperature
        if top_p is not None:
            kwargs["top_p"] = top_p
        return kwargs


class AnthropicProvider(AnthropicBaseProvider):
    """Backward-compatible wrapper.

    New orchestration should instantiate AnthropicGuardedProvider or
    AnthropicLegacyProvider via the registry.
    """

    def _sampling_kwargs(
        self,
        model: str,
        provider_config: ProviderConfig,
    ) -> dict[str, float]:
        kwargs: dict[str, float] = {}
        temperature = provider_config.temperature if provider_config.temperature_enabled else None
        top_p = provider_config.top_p if provider_config.top_p_enabled else None
        if _needs_top_p_guard(model) and temperature is not None and top_p is not None:
            log.info("Anthropic model %s rejects temperature + top_p; omitting top_p", model)
            top_p = None
        if temperature is not None:
            kwargs["temperature"] = temperature
        if top_p is not None:
            kwargs["top_p"] = top_p
        return kwargs


def _classify(exc: Exception) -> ProviderError:
    detail = repr(exc)
    if _ANTHROPIC_AVAILABLE and isinstance(exc, _AntAuthErr):
        return ProviderAuthError(
            "Anthropic authentication failed — check your API key.", detail=detail
        )
    if _ANTHROPIC_AVAILABLE and isinstance(exc, _AntRateLimitErr):
        return ProviderRateLimitError(
            "Anthropic rate limit reached. Wait and retry.", detail=detail
        )
    type_name = type(exc).__name__
    if "AuthenticationError" in type_name or "authentication" in str(exc).lower():
        return ProviderAuthError(
            "Anthropic authentication failed — check your API key.", detail=detail
        )
    if "RateLimitError" in type_name:
        return ProviderRateLimitError(
            "Anthropic rate limit reached. Wait and retry.", detail=detail
        )
    return ProviderError(f"Anthropic error ({type_name})", detail=detail)
