"""tests/test_packet_dispatch.py — Packet dispatch integration tests."""
from __future__ import annotations

from unittest.mock import patch

from core.provider_contract import ProviderProfile
from core.types import ProviderConfig, ProviderName, SecretStr
from services.session_turn_adapter import ProviderTurnAdapter


class TestPacketDispatchRouting:
    """Verify that ProviderTurnAdapter routes to packet API when available."""

    def test_supports_packet_api_false_for_base(self) -> None:
        """Legacy providers that don't override execute_packet return False."""
        from providers.base import BaseProvider

        class LegacyStub(BaseProvider):
            def generate(self, **kw: object) -> tuple[str, int]:
                return ("text", 1)

            def generate_stream(self, **kw: object) -> None:
                pass

        assert ProviderTurnAdapter._supports_packet_api(LegacyStub("key")) is False

    def test_supports_packet_api_true_for_ollama(self) -> None:
        """OllamaProvider overrides execute_packet, should return True."""
        from providers.ollama_provider import OllamaProvider

        provider = OllamaProvider("http://localhost:11434")
        assert ProviderTurnAdapter._supports_packet_api(provider) is True

    def test_supports_packet_api_false_for_non_provider(self) -> None:
        """Non-BaseProvider objects should return False."""
        assert ProviderTurnAdapter._supports_packet_api("not a provider") is False


class TestProfileResolution:
    """Profile ID resolution from config."""

    def test_no_profiles_returns_none(self) -> None:
        adapter = ProviderTurnAdapter(
            provider_name=ProviderName.OLLAMA,
            api_key=SecretStr("http://localhost:11434"),
            model_id="gemma3:2b",
            provider_config=ProviderConfig(),
            max_output_tokens=100,
            context_turns=5,
            stream=False,
        )
        assert adapter._resolve_profile_id() is None

    def test_matching_profile_resolves(self) -> None:
        from providers.registry import ProviderProfileRegistry

        reg = ProviderProfileRegistry()
        reg.register_profile(ProviderProfile(
            profile_id="ollama/gemma4-e2b", provider_id="ollama",
        ))

        with patch("services.session_turn_adapter.get_profile_registry", return_value=reg):
            adapter = ProviderTurnAdapter(
                provider_name=ProviderName.OLLAMA,
                api_key=SecretStr("http://localhost:11434"),
                model_id="gemma3:2b",
                provider_config=ProviderConfig(),
                max_output_tokens=100,
                context_turns=5,
                stream=False,
                profile_ids=("ollama/gemma4-e2b",),
            )
            assert adapter._resolve_profile_id() == "ollama/gemma4-e2b"

    def test_wrong_provider_returns_none(self) -> None:
        from providers.registry import ProviderProfileRegistry

        reg = ProviderProfileRegistry()
        reg.register_profile(ProviderProfile(
            profile_id="openai/gpt-4o", provider_id="openai",
        ))

        with patch("services.session_turn_adapter.get_profile_registry", return_value=reg):
            adapter = ProviderTurnAdapter(
                provider_name=ProviderName.OLLAMA,
                api_key=SecretStr("http://localhost:11434"),
                model_id="gemma3:2b",
                provider_config=ProviderConfig(),
                max_output_tokens=100,
                context_turns=5,
                stream=False,
                profile_ids=("openai/gpt-4o",),
            )
            assert adapter._resolve_profile_id() is None
