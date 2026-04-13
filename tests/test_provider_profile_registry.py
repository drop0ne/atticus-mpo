"""tests/test_provider_profile_registry.py — Patch 7 profile registry."""
from __future__ import annotations

from core.provider_contract import ProviderProfile
from providers.registry import (
    ProviderProfileRegistry,
    get_capabilities,
    get_profile_registry,
)
from core.types import ProviderName


class TestProviderProfileRegistry:

    def test_register_and_get(self) -> None:
        reg = ProviderProfileRegistry()
        profile = ProviderProfile(profile_id="test-profile", provider_id="openai")
        reg.register_profile(profile)
        assert reg.get_profile("test-profile") is profile

    def test_get_missing_returns_none(self) -> None:
        reg = ProviderProfileRegistry()
        assert reg.get_profile("nonexistent") is None

    def test_has_profile(self) -> None:
        reg = ProviderProfileRegistry()
        profile = ProviderProfile(profile_id="exists", provider_id="anthropic")
        reg.register_profile(profile)
        assert reg.has_profile("exists") is True
        assert reg.has_profile("missing") is False

    def test_list_profiles_all(self) -> None:
        reg = ProviderProfileRegistry()
        p1 = ProviderProfile(profile_id="a", provider_id="openai")
        p2 = ProviderProfile(profile_id="b", provider_id="ollama")
        reg.register_profile(p1)
        reg.register_profile(p2)
        assert len(reg.list_profiles()) == 2

    def test_list_profiles_filtered_by_provider(self) -> None:
        reg = ProviderProfileRegistry()
        p1 = ProviderProfile(profile_id="cloud", provider_id="openai")
        p2 = ProviderProfile(profile_id="local", provider_id="ollama")
        p3 = ProviderProfile(profile_id="local2", provider_id="ollama")
        reg.register_profile(p1)
        reg.register_profile(p2)
        reg.register_profile(p3)
        ollama_profiles = reg.list_profiles(provider_id="ollama")
        assert len(ollama_profiles) == 2
        assert all(p.provider_id == "ollama" for p in ollama_profiles)

    def test_overwrite_existing_profile(self) -> None:
        reg = ProviderProfileRegistry()
        p1 = ProviderProfile(profile_id="dup", provider_id="openai")
        p2 = ProviderProfile(profile_id="dup", provider_id="anthropic")
        reg.register_profile(p1)
        reg.register_profile(p2)
        assert reg.get_profile("dup") is p2  # last write wins

    def test_singleton_accessible(self) -> None:
        reg = get_profile_registry()
        assert isinstance(reg, ProviderProfileRegistry)


class TestExistingRoutingRegression:
    """Existing provider routing must still work after Patch 7."""

    def test_get_capabilities_returns_ollama(self) -> None:
        caps = get_capabilities(ProviderName.OLLAMA)
        assert caps.supports_streaming is True
        assert caps.local_execution is True

    def test_get_capabilities_returns_openai(self) -> None:
        caps = get_capabilities(ProviderName.OPENAI)
        assert caps.supports_streaming is True
