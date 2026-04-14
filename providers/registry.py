"""Provider factory and registry for Atticus."""
from __future__ import annotations

from core.errors import ProviderError
from core.logging_config import get_logger
from core.provider_contract import ProviderProfile, WorkloadClass
from core.trace_context import trace_fields
from core.types import ProviderCapabilities, ProviderName, SecretStr
from providers.anthropic_provider import AnthropicGuardedProvider, AnthropicLegacyProvider
from providers.base import BaseProvider
from providers.gemini_provider import GeminiExperimentalProvider, GeminiStandardProvider
from providers.model_catalog import ModelCatalogService, ModelOption
from providers.ollama_provider import OllamaProvider
from providers.openai_provider import OpenAIGPTProvider, OpenAIO1Provider

log = get_logger("provider_registry")

PROVIDER_CAPABILITIES: dict[ProviderName, ProviderCapabilities] = {
    ProviderName.OPENAI: ProviderCapabilities(
        supports_streaming=True,
        supports_system_messages=True,
        supports_json_mode=True,
    ),
    ProviderName.ANTHROPIC: ProviderCapabilities(
        supports_streaming=True,
        supports_system_messages=True,
    ),
    ProviderName.GEMINI: ProviderCapabilities(
        supports_streaming=True,
        supports_system_messages=True,
        supports_json_mode=True,
    ),
    ProviderName.OLLAMA: ProviderCapabilities(
        supports_streaming=True,
        supports_system_messages=True,
        local_execution=True,
    ),
}

_CATALOG = ModelCatalogService()


def create_provider(
    api_key: SecretStr,
    model_option: ModelOption,
    *,
    ollama_timeout_seconds: float = 360.0,
) -> BaseProvider:
    log.debug(
        "create_provider: provider=%s model=%s thinking=%s exclusive_samplers=%s  %s",
        model_option.provider.value, model_option.model_id,
        model_option.thinking_support, model_option.requires_mutually_exclusive_samplers,
        trace_fields(),
    )
    raw_key = api_key.get_secret()
    if not raw_key:
        raise ProviderError(f"API key missing for provider: {model_option.provider.value}")

    if model_option.provider == ProviderName.OPENAI:
        if model_option.requires_developer_role and not model_option.supports_sampling:
            return OpenAIO1Provider(raw_key)
        return OpenAIGPTProvider(raw_key)

    if model_option.provider == ProviderName.ANTHROPIC:
        if model_option.requires_mutually_exclusive_samplers:
            return AnthropicGuardedProvider(raw_key)
        return AnthropicLegacyProvider(raw_key)

    if model_option.provider == ProviderName.GEMINI:
        if model_option.thinking_support:
            return GeminiExperimentalProvider(raw_key)
        return GeminiStandardProvider(raw_key)

    if model_option.provider == ProviderName.OLLAMA:
        return OllamaProvider(raw_key, timeout_seconds=ollama_timeout_seconds)

    raise ProviderError(f"Unknown provider routing requested: {model_option.provider.value}")


def get_provider(
    name: ProviderName,
    api_key: str,
    model_id: str | None = None,
    *,
    ollama_timeout_seconds: float = 360.0,
) -> BaseProvider:
    """Backward-compatible factory wrapper.

    New call sites should pass a resolved ModelOption to create_provider(). This
    helper remains for older code/tests and resolves capabilities centrally.
    """

    resolved_model_id = model_id or ""
    model_option = _CATALOG.get_model_option(name, resolved_model_id)
    return create_provider(
        SecretStr(api_key), model_option,
        ollama_timeout_seconds=ollama_timeout_seconds,
    )


def get_capabilities(name: ProviderName) -> ProviderCapabilities:
    return PROVIDER_CAPABILITIES.get(
        name,
        ProviderCapabilities(supports_streaming=False, supports_system_messages=False),
    )


# ── Provider Profile Registry (KERNEL-STAB-v1, Patch 7) ─────────────────


class ProviderProfileRegistry:
    """Runtime registry of provider profiles.

    Maps profile_id -> ProviderProfile. Populated at startup from
    catalog discovery and operator configuration. Separate from
    ModelCatalogService (which resolves "what models exist") — the
    profile registry resolves "what can this model do."
    """

    def __init__(self) -> None:
        self._profiles: dict[str, ProviderProfile] = {}

    def register_profile(self, profile: ProviderProfile) -> None:
        self._profiles[profile.profile_id] = profile
        log.debug(
            "Registered provider profile: %s (provider=%s)",
            profile.profile_id,
            profile.provider_id,
        )

    def get_profile(self, profile_id: str) -> ProviderProfile | None:
        return self._profiles.get(profile_id)

    def list_profiles(
        self, provider_id: str | None = None,
    ) -> list[ProviderProfile]:
        if provider_id is None:
            return list(self._profiles.values())
        return [
            p for p in self._profiles.values() if p.provider_id == provider_id
        ]

    def has_profile(self, profile_id: str) -> bool:
        return profile_id in self._profiles


_PROFILE_REGISTRY = ProviderProfileRegistry()


def get_profile_registry() -> ProviderProfileRegistry:
    return _PROFILE_REGISTRY


# ── Gemma 4 Ollama Profile Registration (ORCH-20260414-017) ──────────
#
# Canonical Gemma 4 profiles for Ollama-hosted local models.
# profile_id is the registry key; the Ollama daemon tag (model_id)
# may differ at runtime (e.g. "gemma4:e2b" vs "gemma3:2b").
# Daemon-tag mapping is resolved at dispatch time, not here.
#
# Metadata policy: grounded minimal fields only. Unverified fields
# (context_window, max_output_tokens, quantization, VRAM) use defaults.
#
# runtime_model_id: verified Ollama daemon tags from live `ollama list`
# output (2026-04-14). These are the actual dispatch tags, NOT placeholders.

_GEMMA4_PROFILES = (
    ProviderProfile(
        profile_id="ollama/gemma4-e2b",
        provider_id="ollama",
        model_family="gemma4",
        display_name="Gemma 4 E2B (local)",
        local_execution=True,
        workload_class=WorkloadClass.LOCAL,
        runtime_model_id="gemma4:e2b",
    ),
    ProviderProfile(
        profile_id="ollama/gemma4-e4b",
        provider_id="ollama",
        model_family="gemma4",
        display_name="Gemma 4 E4B (local)",
        local_execution=True,
        workload_class=WorkloadClass.LOCAL,
        runtime_model_id="gemma4:e4b",
    ),
    ProviderProfile(
        profile_id="ollama/gemma4-26b",
        provider_id="ollama",
        model_family="gemma4",
        display_name="Gemma 4 26B (local)",
        local_execution=True,
        workload_class=WorkloadClass.LOCAL,
        runtime_model_id="gemma4:26b",
    ),
    ProviderProfile(
        profile_id="ollama/gemma4-31b",
        provider_id="ollama",
        model_family="gemma4",
        display_name="Gemma 4 31B (local)",
        local_execution=True,
        workload_class=WorkloadClass.LOCAL,
        runtime_model_id="gemma4:31b",
    ),
)

for _profile in _GEMMA4_PROFILES:
    _PROFILE_REGISTRY.register_profile(_profile)
