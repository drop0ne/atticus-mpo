"""Gemini provider adapter family using the official Google GenAI SDK."""
from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from google import genai
    from google.genai import types as genai_types
    from google.genai.types import GenerateContentConfig as _GeminiConfig

    _GENAI_AVAILABLE: bool = True  # assumed present when type-checking
else:
    try:
        from google import genai
        from google.genai import types as genai_types
        from google.genai.types import GenerateContentConfig as _GeminiConfig

        _GENAI_AVAILABLE = True
    except ImportError:  # pragma: no cover
        genai = None  # type: ignore[assignment]
        genai_types = None  # type: ignore[assignment]
        _GeminiConfig = object  # type: ignore[assignment,misc]
        _GENAI_AVAILABLE = False

from core.errors import ProviderAuthError, ProviderError, ProviderRateLimitError
from core.logging_config import get_logger
from core.measurements import measured_tokens
from core.trace_context import trace_fields
from core.types import ProviderConfig, Role, Speaker, Turn
from providers.base import MAX_CONTEXT_TURNS, BaseProvider

log = get_logger("gemini_provider")


DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"


def _resolved_model(model: str) -> str:
    normalized = model.strip()
    return normalized or DEFAULT_GEMINI_MODEL


def _gemini_role_for_turn(turn: Turn) -> str:
    if turn.role == Role.ASSISTANT and turn.speaker not in (Speaker.USER, Speaker.SYSTEM, Speaker.PLUGIN):
        return "model"
    return "user"


def _gemini_text_for_turn(turn: Turn) -> str:
    # Test emptiness without trimming an authorized passage or its line endings.
    text = turn.text
    if not text.strip():
        return ""
    if turn.speaker == Speaker.SYSTEM:
        return f"System note: {text}"
    if turn.speaker == Speaker.PLUGIN or turn.plugin_name:
        plugin_name = turn.plugin_name or "plugin"
        return f"Tool result ({plugin_name}): {text}"
    return text


def _append_content(contents: list[dict[str, object]], role: str, text: str) -> None:
    if not text:
        return
    if contents and contents[-1]["role"] == role:
        parts = contents[-1].get("parts")
        if isinstance(parts, list) and parts and isinstance(parts[0], dict):
            previous_text = parts[0].get("text", "")
            if isinstance(previous_text, str):
                parts[0]["text"] = f"{previous_text}\n\n{text}"
                return
    contents.append({"role": role, "parts": [{"text": text}]})


def _build_gemini_contents(transcript: list[Turn], objective: str, context_turns: int) -> list[dict[str, object]]:
    capped = min(context_turns, MAX_CONTEXT_TURNS)
    recent = transcript[-max(1, capped):]
    contents: list[dict[str, object]] = []
    for turn in recent:
        rendered_text = _gemini_text_for_turn(turn)
        if not rendered_text:
            continue
        _append_content(contents, _gemini_role_for_turn(turn), rendered_text)

    objective_text = objective.strip()
    instruction_text = "Continue the conversation honestly and concretely. Build on prior turns without repeating them verbatim."
    if objective_text:
        prompt_text = f"Shared objective:\n{objective_text}\n\n{instruction_text}"
    else:
        prompt_text = instruction_text
    _append_content(contents, "user", prompt_text)
    return contents


def _is_experimental_family(model: str) -> bool:
    normalized = model.strip().lower()
    return any(token in normalized for token in ("preview", "experimental", "exp", "thinking"))


class GeminiBaseProvider(BaseProvider):
    def __init__(self, api_key: str) -> None:
        if not _GENAI_AVAILABLE:
            raise ProviderError("google-genai package not installed. Run: pip install google-genai")
        self._client = genai.Client(api_key=api_key)

    def _config_kwargs(
        self,
        model: str,
        system_prompt: str,
        max_output_tokens: int,
        provider_config: ProviderConfig,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def _config(
        self,
        model: str,
        system_prompt: str,
        max_output_tokens: int,
        provider_config: ProviderConfig,
    ) -> _GeminiConfig:
        return genai_types.GenerateContentConfig(
            **self._config_kwargs(model, system_prompt, max_output_tokens, provider_config)
        )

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
        resolved_model = _resolved_model(model)
        contents = _build_gemini_contents(transcript, objective, context_turns)
        try:
            response = self._client.models.generate_content(
                model=resolved_model,
                contents=cast(Any, contents),
                config=self._config(resolved_model, system_prompt, max_output_tokens, provider_config),
            )
        except Exception as exc:  # pragma: no cover — DEBT-02: provider SDK boundary — classified via _classify()
            raise _classify(exc) from exc

        usage = getattr(response, "usage_metadata", None)
        self._last_output_tokens = getattr(usage, "candidates_token_count", None)
        self._last_input_tokens = getattr(usage, "prompt_token_count", None)
        text = (getattr(response, "text", "") or "").strip()
        tokens = getattr(usage, "candidates_token_count", 0) or max(1, len(text) // 4)
        # Gemini finish_reason lives on candidates[0].finish_reason (an enum).
        candidates = getattr(response, "candidates", None)
        raw_reason = getattr(candidates[0], "finish_reason", None) if candidates else None
        self._last_finish_reason = str(raw_reason) if raw_reason is not None else None
        if not text:
            raise ProviderError("Gemini returned no text output.")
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
        resolved_model = _resolved_model(model)
        contents = _build_gemini_contents(transcript, objective, context_turns)
        try:
            stream = self._client.models.generate_content_stream(
                model=resolved_model,
                contents=cast(Any, contents),
                config=self._config(resolved_model, system_prompt, max_output_tokens, provider_config),
            )
        except Exception as exc:  # pragma: no cover — DEBT-02: provider SDK boundary — classified via _classify()
            raise _classify(exc) from exc

        full: list[str] = []
        self._last_input_tokens = None
        self._last_output_tokens = None
        finish_reason: str | None = None
        try:
            for chunk in stream:
                # Retain each last reliable count, even on a cancellation trailer.
                usage = getattr(chunk, "usage_metadata", None)
                if (inputs := measured_tokens(getattr(usage, "prompt_token_count", None))) is not None:
                    self._last_input_tokens = inputs
                if (outputs := measured_tokens(getattr(usage, "candidates_token_count", None))) is not None:
                    self._last_output_tokens = outputs
                if stop_event.is_set():
                    log.info("Gemini stream cancelled by stop_event")
                    break
                candidates = getattr(chunk, "candidates", None)
                raw_reason = getattr(candidates[0], "finish_reason", None) if candidates else None
                if raw_reason is not None:
                    finish_reason = str(raw_reason)
                chunk_text = getattr(chunk, "text", None)
                if chunk_text is not None and not isinstance(chunk_text, str):
                    raise ProviderError("Gemini returned invalid stream content")
                if chunk_text:
                    full.append(chunk_text)
                    on_token(chunk_text)
        except Exception as exc:  # pragma: no cover — DEBT-02: provider SDK boundary — classified via _classify()
            raise _classify(exc) from exc

        full_text = "".join(full).strip()
        token_count = max(1, len(full_text) // 4) if full_text else 0
        if self._last_output_tokens is not None:
            token_count = self._last_output_tokens
        # A trailing usage-only chunk can follow the terminal candidate.
        self._last_finish_reason = finish_reason
        on_done(full_text, token_count)


class GeminiStandardProvider(GeminiBaseProvider):
    def _config_kwargs(
        self,
        model: str,
        system_prompt: str,
        max_output_tokens: int,
        provider_config: ProviderConfig,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "max_output_tokens": max_output_tokens,
            "presence_penalty": provider_config.presence_penalty,
            "frequency_penalty": provider_config.frequency_penalty,
        }
        if system_prompt.strip():
            kwargs["system_instruction"] = system_prompt
        temperature = provider_config.temperature if provider_config.temperature_enabled else None
        top_p = provider_config.top_p if provider_config.top_p_enabled else None
        if temperature is not None:
            kwargs["temperature"] = temperature
        if top_p is not None:
            kwargs["top_p"] = top_p
        return kwargs


class GeminiExperimentalProvider(GeminiBaseProvider):
    def _config_kwargs(
        self,
        model: str,
        system_prompt: str,
        max_output_tokens: int,
        provider_config: ProviderConfig,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"max_output_tokens": max_output_tokens}
        if system_prompt.strip():
            kwargs["system_instruction"] = system_prompt
        return kwargs


class GeminiProvider(GeminiBaseProvider):
    """Backward-compatible wrapper for older call sites."""

    def _config_kwargs(
        self,
        model: str,
        system_prompt: str,
        max_output_tokens: int,
        provider_config: ProviderConfig,
    ) -> dict[str, Any]:
        if _is_experimental_family(model):
            kwargs: dict[str, Any] = {"max_output_tokens": max_output_tokens}
            if system_prompt.strip():
                kwargs["system_instruction"] = system_prompt
            return kwargs
        kwargs = {
            "max_output_tokens": max_output_tokens,
            "presence_penalty": provider_config.presence_penalty,
            "frequency_penalty": provider_config.frequency_penalty,
        }
        if system_prompt.strip():
            kwargs["system_instruction"] = system_prompt
        temperature = provider_config.temperature if provider_config.temperature_enabled else None
        top_p = provider_config.top_p if provider_config.top_p_enabled else None
        if temperature is not None:
            kwargs["temperature"] = temperature
        if top_p is not None:
            kwargs["top_p"] = top_p
        return kwargs


def _classify(exc: Exception) -> ProviderError:
    detail = repr(exc)
    text = str(exc).lower()
    type_name = type(exc).__name__
    if "auth" in text or "api key" in text or "permission" in text or "unauth" in text:
        return ProviderAuthError("Gemini authentication failed — check your API key.", detail=detail)
    if "rate" in text or "quota" in text or "resource_exhausted" in text:
        return ProviderRateLimitError("Gemini rate limit reached. Wait and retry.", detail=detail)
    return ProviderError(f"Gemini error ({type_name})", detail=detail)
