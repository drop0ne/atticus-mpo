"""
providers/openai_provider.py
─────────────────────────────
OpenAI chat completions adapter family for Atticus v4.

This module now exposes concrete model-family providers so routing can happen
before request construction. Sparse payload construction is preserved: omitted
keys are not sent as None/null placeholders.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from core.errors import ProviderAuthError, ProviderError, ProviderRateLimitError
from core.logging_config import get_logger
from core.measurements import measured_tokens
from core.trace_context import trace_fields
from core.types import ProviderConfig, Turn
from providers.base import BaseProvider, build_provider_prompt

OpenAI: Any
_OAIAuthErr: type[Exception]
_OAIRateLimitErr: type[Exception]

try:
    from openai import AuthenticationError as _ImportedOAIAuthErr
    from openai import OpenAI as _ImportedOpenAIClient
    from openai import RateLimitError as _ImportedOAIRateLimitErr

    OpenAI = _ImportedOpenAIClient
    _OAIAuthErr = _ImportedOAIAuthErr
    _OAIRateLimitErr = _ImportedOAIRateLimitErr
    _OPENAI_AVAILABLE = True
except ImportError:  # pragma: no cover
    OpenAI = None
    _OAIAuthErr = Exception
    _OAIRateLimitErr = Exception
    _OPENAI_AVAILABLE = False

log = get_logger("openai_provider")

# ── Content validation helpers (P0-2) ────────────────────────────────────

_NON_PRINTABLE_THRESHOLD = 0.15  # 15% non-printable chars = corrupted


def _non_printable_ratio(text: str) -> float:
    """Return the fraction of characters that are non-printable/control."""
    if not text:
        return 0.0
    non_printable = sum(
        1 for c in text
        if not c.isprintable() and c not in ("\n", "\r", "\t")
    )
    return non_printable / len(text)


def _is_corrupted_content(text: str) -> bool:
    """Detect if a chunk is likely corrupted (high non-printable ratio)."""
    return _non_printable_ratio(text) > _NON_PRINTABLE_THRESHOLD


def _sanitize_content(text: str) -> str:
    """Remove non-printable characters from corrupted content."""
    return "".join(
        c for c in text
        if c.isprintable() or c in ("\n", "\r", "\t")
    ).strip()


# ── Provider implementation ──────────────────────────────────────────────


def _is_reasoning_family(model: str) -> bool:
    normalized = model.strip().lower()
    return normalized.startswith(("gpt-5", "gpt5", "o1", "o3"))


class OpenAIBaseProvider(BaseProvider):
    def __init__(self, api_key: str) -> None:
        if not _OPENAI_AVAILABLE:
            raise ProviderError("openai package not installed. Run: pip install openai")
        self._client = OpenAI(api_key=api_key)

    def _instruction_role(self, model: str) -> str:
        raise NotImplementedError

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
        stream: bool,
    ) -> dict[str, Any]:
        messages: list[dict[str, str]] = []
        if system_prompt.strip():
            messages.append(
                {
                    "role": self._instruction_role(model),
                    "content": system_prompt,
                }
            )
        messages.append({"role": "user", "content": prompt})

        request: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_completion_tokens": max_output_tokens,
        }
        if stream:
            request["stream"] = True
            request["stream_options"] = {"include_usage": True}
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
            provider_name="OpenAI",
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
                stream=False,
            )
            response = self._client.chat.completions.create(**request)
        except Exception as exc:  # DEBT-02: provider SDK boundary — classified via _classify()
            raise _classify(exc) from exc

        # A malformed answer can still carry billed usage.
        self._last_output_tokens = getattr(response.usage, "completion_tokens", None)
        self._last_input_tokens = getattr(response.usage, "prompt_tokens", None)
        text = (response.choices[0].message.content or "").strip()
        tokens = self._last_output_tokens if self._last_output_tokens is not None else max(1, len(text) // 4)
        self._last_finish_reason = response.choices[0].finish_reason if response.choices else None
        log.debug("OpenAI generate: %d tokens, model=%s, finish_reason=%s", tokens, model, self._last_finish_reason)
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
            provider_name="OpenAI",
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
                stream=True,
            )
            stream = self._client.chat.completions.create(**request)
        except Exception as exc:  # DEBT-02: provider SDK boundary — classified via _classify()
            raise _classify(exc) from exc

        full: list[str] = []
        self._last_input_tokens = None
        self._last_output_tokens = None
        finish_reason: str | None = None
        cancelled = False
        try:
            for chunk in stream:
                # Retain each last reliable count, even on a cancellation trailer.
                usage = getattr(chunk, "usage", None)
                if (inputs := measured_tokens(getattr(usage, "prompt_tokens", None))) is not None:
                    self._last_input_tokens = inputs
                if (outputs := measured_tokens(getattr(usage, "completion_tokens", None))) is not None:
                    self._last_output_tokens = outputs
                if stop_event.is_set():
                    log.info("OpenAI stream cancelled by stop_event")
                    cancelled = True
                    break
                if chunk.choices:
                    choice = chunk.choices[0]
                    # Capture finish_reason from any chunk that carries it
                    if choice.finish_reason:
                        finish_reason = choice.finish_reason
                    delta = choice.delta.content if choice.delta else None
                    if delta is not None and not isinstance(delta, str):
                        raise ProviderError("OpenAI returned invalid stream content")
                    if delta:
                        # P0-2: Validate chunk content is not binary/corrupted
                        if _is_corrupted_content(delta):
                            log.warning(
                                "OpenAI stream: corrupted chunk detected (%d bytes, "
                                "%.1f%% non-printable), sanitizing",
                                len(delta),
                                _non_printable_ratio(delta) * 100,
                            )
                            delta = _sanitize_content(delta)
                            if not delta:
                                continue  # skip entirely corrupted chunks
                        full.append(delta)
                        on_token(delta)
        except Exception as exc:  # DEBT-02: provider SDK boundary — classified via _classify()
            raise _classify(exc) from exc

        full_text = "".join(full).strip()
        token_count = self._last_output_tokens if self._last_output_tokens is not None else max(1, len(full_text) // 4)
        self._last_finish_reason = finish_reason

        # B4 Hotfix (P2/P3): Log stream completion with full diagnostic detail
        if cancelled:
            log.info(
                "OpenAI stream cancelled: model=%s, tokens=%d, finish_reason=%s, text_len=%d",
                model, token_count, finish_reason, len(full_text),
            )
        elif finish_reason == "length":
            if not full_text and token_count > 0:
                log.warning(
                    "OpenAI stream exhausted token budget with no visible output: "
                    "model=%s, tokens=%d — reasoning models may consume all tokens "
                    "for internal thinking. Increase max_output_tokens.",
                    model, token_count,
                )
            else:
                log.warning(
                    "OpenAI stream truncated by token limit: model=%s, tokens=%d, text_len=%d",
                    model, token_count, len(full_text),
                )
        elif finish_reason is None:
            # B4 Hotfix (P2): finish_reason=None is suspicious — the provider
            # should always report a stop reason for non-cancelled streams.
            log.warning(
                "OpenAI stream ended with finish_reason=None: model=%s, tokens=%d, "
                "text_len=%d, input_tokens=%s — may indicate incomplete terminal signal",
                model, token_count, len(full_text), self._last_input_tokens,
            )
        else:
            log.info(
                "OpenAI stream done: model=%s, tokens=%d, finish_reason=%s, text_len=%d",
                model, token_count, finish_reason, len(full_text),
            )

        on_done(full_text, token_count)


class OpenAIGPTProvider(OpenAIBaseProvider):
    def _instruction_role(self, model: str) -> str:
        return "system"

    def _sampling_kwargs(
        self,
        model: str,
        provider_config: ProviderConfig,
    ) -> dict[str, float]:
        kwargs: dict[str, float] = {
            "presence_penalty": provider_config.presence_penalty,
            "frequency_penalty": provider_config.frequency_penalty,
        }
        temperature = provider_config.temperature if provider_config.temperature_enabled else None
        top_p = provider_config.top_p if provider_config.top_p_enabled else None
        if temperature is not None:
            kwargs["temperature"] = temperature
        if top_p is not None:
            kwargs["top_p"] = top_p
        return kwargs


class OpenAIO1Provider(OpenAIBaseProvider):
    def _instruction_role(self, model: str) -> str:
        return "developer"

    def _sampling_kwargs(
        self,
        model: str,
        provider_config: ProviderConfig,
    ) -> dict[str, float]:
        return {}


class OpenAIProvider(OpenAIBaseProvider):
    """Backward-compatible wrapper.

    New orchestration should instantiate OpenAIGPTProvider/OpenAIO1Provider via
    the registry. This class remains so older callers and tests still work.
    """

    def _instruction_role(self, model: str) -> str:
        return "developer" if _is_reasoning_family(model) else "system"

    def _sampling_kwargs(
        self,
        model: str,
        provider_config: ProviderConfig,
    ) -> dict[str, float]:
        if _is_reasoning_family(model):
            return {}
        kwargs: dict[str, float] = {
            "presence_penalty": provider_config.presence_penalty,
            "frequency_penalty": provider_config.frequency_penalty,
        }
        temperature = provider_config.temperature if provider_config.temperature_enabled else None
        top_p = provider_config.top_p if provider_config.top_p_enabled else None
        if temperature is not None:
            kwargs["temperature"] = temperature
        if top_p is not None:
            kwargs["top_p"] = top_p
        return kwargs


def _classify(exc: Exception) -> ProviderError:
    detail = repr(exc)
    if _OPENAI_AVAILABLE and isinstance(exc, _OAIAuthErr):
        return ProviderAuthError(
            "OpenAI authentication failed — check your API key.", detail=detail
        )
    if _OPENAI_AVAILABLE and isinstance(exc, _OAIRateLimitErr):
        return ProviderRateLimitError("OpenAI rate limit reached. Wait and retry.", detail=detail)
    type_name = type(exc).__name__
    if "AuthenticationError" in type_name or "authentication" in str(exc).lower():
        return ProviderAuthError(
            "OpenAI authentication failed — check your API key.", detail=detail
        )
    if "RateLimitError" in type_name:
        return ProviderRateLimitError("OpenAI rate limit reached. Wait and retry.", detail=detail)
    return ProviderError(f"OpenAI error ({type_name})", detail=detail)
