"""
providers/model_catalog.py
───────────────────────────
Model discovery and catalog service for Atticus.

Provides a 3-tier fallback chain for provider model lists:
  1. Live fetch from provider API (requires valid API key)
  2. Cached last-known-good catalog (persisted to disk)
  3. Hardcoded fallback catalog (bundled with the codebase)

Design rules:
- This module contains NO Tkinter or UI logic.
- ModelOption is the normalized type for all model references.
- Capability resolution happens here exactly once per model_id.
- The cache file is written to ~/.atticus/model_cache.json (canonical path).
- Live fetch failures are logged but never raise to the caller — the fallback
  chain handles degradation silently.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Final

from core.logging_config import get_logger
from core.types import ProviderName

log = get_logger("model_catalog")

ATTICUS_DIR: Final[Path] = Path.home() / ".atticus"
CACHE_PATH: Final[Path] = ATTICUS_DIR / "model_cache.json"
CACHE_SCHEMA_VERSION: Final[int] = 2
LEGACY_CACHE_SCHEMA_VERSION: Final[int] = 1


class ModelSource(StrEnum):
    LIVE = "live"
    CACHE = "cache"
    FALLBACK = "fallback"
    CUSTOM = "custom"


class ModelStatus(StrEnum):
    STABLE = "stable"
    ALIAS = "alias"
    PREVIEW = "preview"
    EXPERIMENTAL = "experimental"
    LEGACY = "legacy"
    UNKNOWN = "unknown"


class ModelGeneration(StrEnum):
    """Generation bucket for ordering and demotion logic."""

    PREFERRED = "preferred"
    PREVIOUS = "previous"
    LEGACY = "legacy"


@dataclass(frozen=True, slots=True)
class ModelOption:
    """Normalized model descriptor usable across providers."""

    provider: ProviderName
    model_id: str
    display_name: str
    source: ModelSource = ModelSource.FALLBACK
    status: ModelStatus = ModelStatus.STABLE
    adapter_compatible: bool = True
    generation: ModelGeneration = ModelGeneration.PREFERRED
    context_window: int | None = None
    max_output_tokens: int | None = None
    thinking_support: bool = False
    supports_system_instructions: bool = True
    requires_developer_role: bool = False
    supports_sampling: bool = True
    requires_mutually_exclusive_samplers: bool = False


@dataclass(frozen=True, slots=True)
class CatalogResult:
    """Result of a get_models() call — models plus provenance metadata."""

    provider: ProviderName
    models: tuple[ModelOption, ...]
    source: ModelSource
    fetched_at: str | None = None


ModelCacheItem = str | dict[str, object]
ModelCacheItems = Sequence[ModelCacheItem]


_OPENAI_CHAT_PREFIXES: Final[tuple[str, ...]] = ("gpt-", "chatgpt-", "o1", "o3", "o4")
_OPENAI_EXCLUDED_TOKENS: Final[tuple[str, ...]] = (
    "audio",
    "computer-use",
    "dall-e",
    "deep-research",
    "embedding",
    "image",
    "moderation",
    "realtime",
    "search",
    "sora",
    "transcribe",
    "tts",
    "whisper",
)
_OPENAI_EXCLUDED_PREFIXES: Final[tuple[str, ...]] = ("gpt-oss-",)


def _is_openai_excluded_model(model_id: str) -> bool:
    normalized = model_id.strip().lower()
    if not normalized:
        return True
    if normalized.startswith(_OPENAI_EXCLUDED_PREFIXES):
        return True
    return any(token in normalized for token in _OPENAI_EXCLUDED_TOKENS)


def _is_openai_chat_model(model_id: str) -> bool:
    normalized = model_id.strip().lower()
    if not normalized:
        return False
    if _is_openai_excluded_model(normalized):
        return False
    return normalized.startswith(_OPENAI_CHAT_PREFIXES)


def _legacy_openai_cache_compatible(model_id: str) -> bool:
    return not _is_openai_excluded_model(model_id)


def _coerce_int(value: object) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _openai_cache_entry(raw_model: object) -> dict[str, object] | None:
    model_id = str(getattr(raw_model, "id", "")).strip()
    if not model_id:
        return None
    entry: dict[str, object] = {
        "model_id": model_id,
        "chat_compatible": _is_openai_chat_model(model_id),
    }
    object_type = getattr(raw_model, "object", None)
    if isinstance(object_type, str) and object_type:
        entry["object"] = object_type
    created = _coerce_int(getattr(raw_model, "created", None))
    if created is not None:
        entry["created"] = created
    owned_by = getattr(raw_model, "owned_by", None)
    if isinstance(owned_by, str) and owned_by:
        entry["owned_by"] = owned_by
    return entry


def _cache_model_id(item: ModelCacheItem) -> str | None:
    if isinstance(item, str):
        normalized = item.strip()
        return normalized or None
    if not isinstance(item, dict):
        return None
    raw_model_id = item.get("model_id", item.get("id"))
    if not isinstance(raw_model_id, str):
        return None
    normalized = raw_model_id.strip()
    return normalized or None


def _cache_entry_is_compatible(provider: ProviderName, item: ModelCacheItem, model_id: str) -> bool:
    if isinstance(item, dict):
        adapter_flag = item.get("adapter_compatible")
        if isinstance(adapter_flag, bool):
            return adapter_flag
        if provider == ProviderName.OPENAI:
            chat_flag = item.get("chat_compatible")
            if isinstance(chat_flag, bool):
                return chat_flag
    if provider == ProviderName.OPENAI:
        return _legacy_openai_cache_compatible(model_id)
    return True


def _compatible_model_ids(provider: ProviderName, items: ModelCacheItems) -> list[str]:
    model_ids: list[str] = []
    for item in items:
        model_id = _cache_model_id(item)
        if model_id is None:
            continue
        if not _cache_entry_is_compatible(provider, item, model_id):
            continue
        model_ids.append(model_id)
    return model_ids


def _prepare_cache_items(provider: ProviderName, model_items: ModelCacheItems) -> list[ModelCacheItem]:
    prepared: list[ModelCacheItem] = []
    for item in model_items:
        model_id = _cache_model_id(item)
        if model_id is None:
            continue
        if isinstance(item, dict):
            if provider == ProviderName.OPENAI and "chat_compatible" not in item:
                copied = dict(item)
                copied["chat_compatible"] = _legacy_openai_cache_compatible(model_id)
                prepared.append(copied)
            else:
                prepared.append(dict(item))
            continue
        if provider == ProviderName.OPENAI:
            prepared.append({
                "model_id": model_id,
                "chat_compatible": _legacy_openai_cache_compatible(model_id),
            })
            continue
        prepared.append(model_id)
    return prepared


_FALLBACK_OPENAI: Final[tuple[str, ...]] = (
    "gpt-5.4",
    "gpt-5.2",
    "gpt-5-mini",
    "gpt-5-nano",
    "gpt-5",
    "gpt-4.1",
    "gpt-4.1-mini",
    "gpt-4.1-nano",
    "gpt-4o",
    "gpt-4o-mini",
)

_OPENAI_CATALOG: Final[tuple[ModelOption, ...]] = (
    ModelOption(
        provider=ProviderName.OPENAI,
        model_id="gpt-5.4",
        display_name="GPT-5.4 — Flagship [preferred]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREFERRED,
        context_window=1_050_000,
        max_output_tokens=128_000,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.OPENAI,
        model_id="gpt-5.2",
        display_name="GPT-5.2 — Flagship [preferred]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREFERRED,
        context_window=400_000,
        max_output_tokens=128_000,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.OPENAI,
        model_id="gpt-5-mini",
        display_name="GPT-5 mini — Balanced [preferred]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREFERRED,
        context_window=400_000,
        max_output_tokens=128_000,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.OPENAI,
        model_id="gpt-5-nano",
        display_name="GPT-5 nano — Fast/Cheap [preferred]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREFERRED,
        context_window=400_000,
        max_output_tokens=128_000,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.OPENAI,
        model_id="gpt-5",
        display_name="GPT-5 — Previous flagship [previous]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREVIOUS,
        context_window=400_000,
        max_output_tokens=128_000,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.OPENAI,
        model_id="gpt-4.1",
        display_name="GPT-4.1 — Non-reasoning [previous]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREVIOUS,
        context_window=1_047_576,
        max_output_tokens=32_768,
        thinking_support=False,
    ),
    ModelOption(
        provider=ProviderName.OPENAI,
        model_id="gpt-4.1-mini",
        display_name="GPT-4.1 mini — Compact [previous]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREVIOUS,
        context_window=1_047_576,
        max_output_tokens=32_768,
        thinking_support=False,
    ),
    ModelOption(
        provider=ProviderName.OPENAI,
        model_id="gpt-4.1-nano",
        display_name="GPT-4.1 nano — Fastest 4.1 [previous]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREVIOUS,
        context_window=1_047_576,
        max_output_tokens=32_768,
        thinking_support=False,
    ),
    ModelOption(
        provider=ProviderName.OPENAI,
        model_id="gpt-4o",
        display_name="GPT-4o — Omni [legacy]",
        status=ModelStatus.LEGACY,
        generation=ModelGeneration.LEGACY,
        context_window=128_000,
        max_output_tokens=16_384,
        thinking_support=False,
    ),
    ModelOption(
        provider=ProviderName.OPENAI,
        model_id="gpt-4o-mini",
        display_name="GPT-4o mini — Omni compact [legacy]",
        status=ModelStatus.LEGACY,
        generation=ModelGeneration.LEGACY,
        context_window=128_000,
        max_output_tokens=16_384,
        thinking_support=False,
    ),
)

_FALLBACK_ANTHROPIC: Final[tuple[str, ...]] = (
    "claude-sonnet-4-6",
    "claude-opus-4-6",
    "claude-haiku-4-5-20251001",
    "claude-sonnet-4-5",
    "claude-opus-4-5",
    "claude-opus-4-1",
    "claude-sonnet-4-20250514",
)

_ANTHROPIC_CATALOG: Final[tuple[ModelOption, ...]] = (
    ModelOption(
        provider=ProviderName.ANTHROPIC,
        model_id="claude-sonnet-4-6",
        display_name="Sonnet 4.6 — Balanced [preferred]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREFERRED,
        context_window=200_000,
        max_output_tokens=16_384,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.ANTHROPIC,
        model_id="claude-opus-4-6",
        display_name="Opus 4.6 — Flagship [preferred]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREFERRED,
        context_window=200_000,
        max_output_tokens=32_000,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.ANTHROPIC,
        model_id="claude-haiku-4-5-20251001",
        display_name="Haiku 4.5 — Fast/Cheap [preferred]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREFERRED,
        context_window=200_000,
        max_output_tokens=8_192,
        thinking_support=False,
    ),
    ModelOption(
        provider=ProviderName.ANTHROPIC,
        model_id="claude-sonnet-4-5",
        display_name="Sonnet 4.5 [previous]",
        status=ModelStatus.ALIAS,
        generation=ModelGeneration.PREVIOUS,
        context_window=200_000,
        max_output_tokens=16_384,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.ANTHROPIC,
        model_id="claude-opus-4-5",
        display_name="Opus 4.5 [previous]",
        status=ModelStatus.ALIAS,
        generation=ModelGeneration.PREVIOUS,
        context_window=200_000,
        max_output_tokens=32_000,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.ANTHROPIC,
        model_id="claude-opus-4-1",
        display_name="Opus 4.1 [previous]",
        status=ModelStatus.ALIAS,
        generation=ModelGeneration.PREVIOUS,
        context_window=200_000,
        max_output_tokens=32_000,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.ANTHROPIC,
        model_id="claude-sonnet-4-20250514",
        display_name="Sonnet 4 [legacy]",
        status=ModelStatus.LEGACY,
        generation=ModelGeneration.LEGACY,
        context_window=200_000,
        max_output_tokens=16_384,
        thinking_support=True,
    ),
)

_FALLBACK_GEMINI: Final[tuple[str, ...]] = (
    "gemini-3-pro-preview",
    "gemini-2.5-pro",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
)

_GEMINI_CATALOG: Final[tuple[ModelOption, ...]] = (
    ModelOption(
        provider=ProviderName.GEMINI,
        model_id="gemini-2.5-pro",
        display_name="Gemini 2.5 Pro — Reasoning [preferred]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREFERRED,
        context_window=1_048_576,
        max_output_tokens=65_536,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.GEMINI,
        model_id="gemini-2.5-flash",
        display_name="Gemini 2.5 Flash — Fast [preferred]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREFERRED,
        context_window=1_048_576,
        max_output_tokens=65_536,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.GEMINI,
        model_id="gemini-2.5-flash-lite",
        display_name="Gemini 2.5 Flash-Lite — Cheap [preferred]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREFERRED,
        context_window=1_048_576,
        max_output_tokens=65_536,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.GEMINI,
        model_id="gemini-3-pro-preview",
        display_name="Gemini 3 Pro — Preview [preview]",
        status=ModelStatus.PREVIEW,
        generation=ModelGeneration.PREFERRED,
        context_window=1_048_576,
        max_output_tokens=65_536,
        thinking_support=True,
    ),
    ModelOption(
        provider=ProviderName.GEMINI,
        model_id="gemini-2.0-flash",
        display_name="Gemini 2.0 Flash [previous]",
        status=ModelStatus.STABLE,
        generation=ModelGeneration.PREVIOUS,
        context_window=1_048_576,
        max_output_tokens=8_192,
        thinking_support=True,
    ),
)

_FALLBACKS: Final[dict[ProviderName, tuple[str, ...]]] = {
    ProviderName.OPENAI: _FALLBACK_OPENAI,
    ProviderName.ANTHROPIC: _FALLBACK_ANTHROPIC,
    ProviderName.GEMINI: _FALLBACK_GEMINI,
}



# B2: Ollama local-provider catalog (placeholder tags)
_OLLAMA_CATALOG: Final[tuple[ModelOption, ...]] = (
    ModelOption(
        provider=ProviderName.OLLAMA,
        model_id="gemma3:2b",
        display_name="Gemma 4 2B Edge (local)",
        source=ModelSource.FALLBACK,
        status=ModelStatus.STABLE,
        context_window=8192,
        max_output_tokens=2048,
    ),
    ModelOption(
        provider=ProviderName.OLLAMA,
        model_id="gemma3:4b",
        display_name="Gemma 4 4B Edge (local)",
        source=ModelSource.FALLBACK,
        status=ModelStatus.STABLE,
        context_window=8192,
        max_output_tokens=4096,
    ),
    ModelOption(
        provider=ProviderName.OLLAMA,
        model_id="gemma3:27b",
        display_name="Gemma 4 27B (local)",
        source=ModelSource.FALLBACK,
        status=ModelStatus.STABLE,
        context_window=8192,
        max_output_tokens=8192,
    ),
    ModelOption(
        provider=ProviderName.OLLAMA,
        model_id="gemma3:27b-it",
        display_name="Gemma 4 31B Full (local)",
        source=ModelSource.FALLBACK,
        status=ModelStatus.STABLE,
        context_window=128000,
        max_output_tokens=8192,
    ),
)

_PROVIDER_CATALOGS: Final[dict[ProviderName, tuple[ModelOption, ...]]] = {
    ProviderName.OPENAI: _OPENAI_CATALOG,
    ProviderName.ANTHROPIC: _ANTHROPIC_CATALOG,
    ProviderName.GEMINI: _GEMINI_CATALOG,
    ProviderName.OLLAMA: _OLLAMA_CATALOG,
}

_PROVIDER_LOOKUPS: Final[dict[ProviderName, dict[str, ModelOption]]] = {
    provider: {option.model_id.lower(): option for option in options}
    for provider, options in _PROVIDER_CATALOGS.items()
}


def resolve_model_capabilities(provider: ProviderName, model_id: str) -> dict[str, bool]:
    """Resolve model-family capabilities from a provider + model identifier.

    This is the single source of truth for factory routing and UI guard state.
    Callers must consume the resulting booleans instead of reparsing model IDs.
    """

    normalized = model_id.strip().lower()
    capabilities: dict[str, bool] = {
        "supports_system_instructions": True,
        "requires_developer_role": False,
        "supports_sampling": True,
        "requires_mutually_exclusive_samplers": False,
        "thinking_support": False,
    }

    if provider == ProviderName.OPENAI:
        if normalized.startswith(("o1", "o3", "gpt-5", "gpt5")):
            capabilities["requires_developer_role"] = True
            capabilities["supports_sampling"] = False
            capabilities["thinking_support"] = True
    elif provider == ProviderName.ANTHROPIC:
        if not normalized.startswith(("claude-2", "claude-instant")):
            capabilities["requires_mutually_exclusive_samplers"] = True
            capabilities["thinking_support"] = True
    elif provider == ProviderName.GEMINI and any(
        token in normalized for token in ("preview", "experimental", "exp", "thinking")
    ):
        capabilities["thinking_support"] = True

    return capabilities


def _make_model_option(
    *,
    provider: ProviderName,
    model_id: str,
    display_name: str,
    source: ModelSource,
    status: ModelStatus,
    adapter_compatible: bool = True,
    generation: ModelGeneration = ModelGeneration.PREFERRED,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
    thinking_support: bool | None = None,
) -> ModelOption:
    caps = resolve_model_capabilities(provider, model_id)
    resolved_thinking = caps["thinking_support"] if thinking_support is None else (thinking_support or caps["thinking_support"])
    return ModelOption(
        provider=provider,
        model_id=model_id,
        display_name=display_name,
        source=source,
        status=status,
        adapter_compatible=adapter_compatible,
        generation=generation,
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        thinking_support=resolved_thinking,
        supports_system_instructions=caps["supports_system_instructions"],
        requires_developer_role=caps["requires_developer_role"],
        supports_sampling=caps["supports_sampling"],
        requires_mutually_exclusive_samplers=caps["requires_mutually_exclusive_samplers"],
    )


def _apply_capabilities(option: ModelOption) -> ModelOption:
    caps = resolve_model_capabilities(option.provider, option.model_id)
    return replace(
        option,
        thinking_support=(option.thinking_support or caps["thinking_support"]),
        supports_system_instructions=caps["supports_system_instructions"],
        requires_developer_role=caps["requires_developer_role"],
        supports_sampling=caps["supports_sampling"],
        requires_mutually_exclusive_samplers=caps["requires_mutually_exclusive_samplers"],
    )


def _make_fallback_options(provider: ProviderName) -> tuple[ModelOption, ...]:
    catalog = _PROVIDER_CATALOGS.get(provider)
    if catalog is not None:
        return tuple(_apply_capabilities(replace(option, source=ModelSource.FALLBACK)) for option in catalog)
    return tuple(
        _make_model_option(
            provider=provider,
            model_id=mid,
            display_name=mid,
            source=ModelSource.FALLBACK,
            status=ModelStatus.STABLE,
        )
        for mid in _FALLBACKS.get(provider, ())
    )


def _normalize_model_options(
    provider: ProviderName,
    model_ids: list[str],
    *,
    source: ModelSource,
) -> tuple[ModelOption, ...]:
    lookup = _PROVIDER_LOOKUPS.get(provider, {})
    options: list[ModelOption] = []
    for raw_model_id in model_ids:
        normalized = raw_model_id.strip()
        if not normalized:
            continue
        known = lookup.get(normalized.lower())
        if known is not None:
            options.append(_apply_capabilities(replace(known, source=source)))
            continue
        options.append(
            _make_model_option(
                provider=provider,
                model_id=normalized,
                display_name=normalized,
                source=source,
                status=ModelStatus.UNKNOWN,
            )
        )
    return tuple(options)


def _read_cache(provider: ProviderName) -> CatalogResult | None:
    if not CACHE_PATH.exists():
        return None
    try:
        raw = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        schema_version = raw.get("schema_version") if isinstance(raw, dict) else None
        if not isinstance(raw, dict) or schema_version not in (LEGACY_CACHE_SCHEMA_VERSION, CACHE_SCHEMA_VERSION):
            return None
        provider_data = raw.get("providers", {}).get(provider.value)
        if not isinstance(provider_data, dict):
            return None
        fetched_at = provider_data.get("fetched_at", "")
        raw_models = provider_data.get("models", [])
        if not isinstance(raw_models, list) or not raw_models:
            return None
        models = _normalize_model_options(
            provider,
            _compatible_model_ids(provider, raw_models),
            source=ModelSource.CACHE,
        )
        if not models:
            return None
        return CatalogResult(
            provider=provider,
            models=models,
            source=ModelSource.CACHE,
            fetched_at=fetched_at or None,
        )
    except (json.JSONDecodeError, OSError, KeyError) as exc:
        log.debug("Cache read failed for %s: %s", provider.value, exc)
        return None


def _write_cache(provider: ProviderName, model_items: ModelCacheItems) -> None:
    try:
        ATTICUS_DIR.mkdir(parents=True, exist_ok=True)
        existing: dict[str, object] = {}
        if CACHE_PATH.exists():
            try:
                existing = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
                if not isinstance(existing, dict):
                    existing = {}
            except (json.JSONDecodeError, OSError):
                existing = {}

        existing["schema_version"] = CACHE_SCHEMA_VERSION
        providers = existing.get("providers")
        if not isinstance(providers, dict):
            providers = {}
            existing["providers"] = providers

        from datetime import UTC, datetime

        prepared_models = _prepare_cache_items(provider, model_items)
        providers[provider.value] = {
            "fetched_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
            "models": prepared_models,
        }

        CACHE_PATH.write_text(
            json.dumps(existing, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        log.info("Wrote %s models to cache for %s", len(prepared_models), provider.value)
    except OSError as exc:
        log.warning("Cache write failed for %s: %s", provider.value, exc)


def _fetch_live_openai(api_key: str) -> ModelCacheItems | None:
    try:
        import openai

        client = openai.OpenAI(api_key=api_key)
        models = client.models.list()
        entries: list[dict[str, object]] = []
        for raw_model in models.data:
            entry = _openai_cache_entry(raw_model)
            if entry is None:
                continue
            if not bool(entry["chat_compatible"]):
                continue
            entries.append(entry)
        entries.sort(key=lambda item: str(item["model_id"]))
        return entries if entries else None
    except Exception as exc:  # DEBT-02: SDK boundary — live catalog discovery
        log.info("Live fetch failed for OpenAI: %s", exc)
        return None


def _fetch_live_anthropic(api_key: str) -> ModelCacheItems | None:
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=api_key)
        result = client.models.list(limit=100)
        ids = sorted(m.id for m in result.data)
        return ids if ids else None
    except Exception as exc:  # DEBT-02: SDK boundary — live catalog discovery
        log.info("Live fetch failed for Anthropic: %s", exc)
        return None


def _fetch_live_gemini(api_key: str) -> ModelCacheItems | None:
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        raw_models = client.models.list()
        ids = sorted(
            m.name.removeprefix("models/")
            for m in raw_models
            if m.name and "gemini" in m.name.lower()
        )
        return ids if ids else None
    except Exception as exc:  # DEBT-02: SDK boundary — live catalog discovery
        log.info("Live fetch failed for Gemini: %s", exc)
        return None


_LiveFetcher = Callable[[str], ModelCacheItems | None]


def _fetch_live_ollama(endpoint: str) -> ModelCacheItems | None:
    """Fetch installed models from Ollama daemon via GET /api/tags."""
    from providers.ollama_catalog import discover_models
    try:
        models = discover_models(endpoint)
        if not models:
            return None
        return [{"id": m.name, "display_name": m.display_name} for m in models]
    except Exception as exc:
        log.warning("Ollama live fetch failed: %s", exc)
        return None

_LIVE_FETCHERS: dict[ProviderName, _LiveFetcher] = {
    ProviderName.OPENAI: _fetch_live_openai,
    ProviderName.ANTHROPIC: _fetch_live_anthropic,
    ProviderName.GEMINI: _fetch_live_gemini,
    ProviderName.OLLAMA: _fetch_live_ollama,
}


class ModelCatalogService:
    """Stateless service for model discovery."""

    def get_models(
        self,
        provider: ProviderName,
        api_key: str | None = None,
        force_refresh: bool = False,
    ) -> CatalogResult:
        if api_key and (force_refresh or not _read_cache(provider)):
            live_items = self._fetch_live(provider, api_key)
            if live_items:
                _write_cache(provider, live_items)
                from datetime import UTC, datetime

                models = _normalize_model_options(
                    provider,
                    _compatible_model_ids(provider, live_items),
                    source=ModelSource.LIVE,
                )
                return CatalogResult(
                    provider=provider,
                    models=models,
                    source=ModelSource.LIVE,
                    fetched_at=datetime.now(tz=UTC).isoformat(timespec="seconds"),
                )

        cached = _read_cache(provider)
        if cached:
            return cached

        return CatalogResult(
            provider=provider,
            models=_make_fallback_options(provider),
            source=ModelSource.FALLBACK,
        )

    def get_fallback_models(self, provider: ProviderName) -> CatalogResult:
        return CatalogResult(
            provider=provider,
            models=_make_fallback_options(provider),
            source=ModelSource.FALLBACK,
        )

    def get_model_option(
        self,
        provider: ProviderName,
        model_id: str,
        *,
        api_key: str | None = None,
        force_refresh: bool = False,
    ) -> ModelOption:
        normalized = model_id.strip().lower()
        catalog = self.get_models(provider, api_key=api_key, force_refresh=force_refresh)
        for option in catalog.models:
            if option.model_id.strip().lower() == normalized:
                return option
            if option.display_name.strip().lower() == normalized:
                return option

        stripped = model_id.strip()
        return _make_model_option(
            provider=provider,
            model_id=stripped,
            display_name=stripped,
            source=ModelSource.CUSTOM,
            status=ModelStatus.UNKNOWN,
        )

    def _fetch_live(self, provider: ProviderName, api_key: str) -> ModelCacheItems | None:
        fetcher = _LIVE_FETCHERS.get(provider)
        if fetcher is None:
            return None
        return fetcher(api_key)
