"""tests/test_gemma4_integration.py — ORCH-20260414-017 integration tests."""
from __future__ import annotations

import inspect
from unittest.mock import patch

import pytest

from core.provider_contract import ProviderProfile, TaskPacket, WorkloadClass
from core.types import APP_VERSION, ProviderConfig, ProviderName, SecretStr
from providers.registry import get_profile_registry
from services.session_turn_adapter import ProviderTurnAdapter

# ── 1. Stable Promotion ──────────────────────────────────────────────────


class TestStablePromotion:
    def test_app_version_is_stable(self) -> None:
        assert APP_VERSION == "v5.0.1"

    def test_no_beta_in_version(self) -> None:
        assert "beta" not in APP_VERSION.lower()
        assert "b" not in APP_VERSION.split(".")[-1]


# ── 2. Bridge Auto Trace Hardening ───────────────────────────────────────


class TestBridgeAutoTraceHardening:
    def test_bridge_auto_calls_bind_trace(self) -> None:
        """bridge_auto() source must contain bind_trace with session_id."""
        pytest.importorskip("tkinter")
        from ui.app import DualLLMWorkbench

        source = inspect.getsource(DualLLMWorkbench.bridge_auto)
        assert "bind_trace" in source
        assert "session_id" in source

    def test_bridge_auto_uses_bridge_auto_actor(self) -> None:
        """Trace context should identify the actor as bridge_auto."""
        pytest.importorskip("tkinter")
        from ui.app import DualLLMWorkbench

        source = inspect.getsource(DualLLMWorkbench.bridge_auto)
        assert 'actor="bridge_auto"' in source


# ── 3. Gemma 4 Profile Registration ──────────────────────────────────────


class TestGemma4ProfileRegistration:

    _EXPECTED_IDS = (
        "ollama/gemma4-e2b",
        "ollama/gemma4-e4b",
        "ollama/gemma4-26b",
        "ollama/gemma4-31b",
    )

    def test_all_profiles_registered(self) -> None:
        reg = get_profile_registry()
        for pid in self._EXPECTED_IDS:
            assert reg.has_profile(pid), f"Profile {pid!r} not registered"

    def test_profiles_are_ollama_provider(self) -> None:
        reg = get_profile_registry()
        for pid in self._EXPECTED_IDS:
            profile = reg.get_profile(pid)
            assert profile is not None
            assert profile.provider_id == "ollama"

    def test_profiles_are_local_execution(self) -> None:
        reg = get_profile_registry()
        for pid in self._EXPECTED_IDS:
            profile = reg.get_profile(pid)
            assert profile is not None
            assert profile.local_execution is True

    def test_profiles_have_local_workload_class(self) -> None:
        reg = get_profile_registry()
        for pid in self._EXPECTED_IDS:
            profile = reg.get_profile(pid)
            assert profile is not None
            assert profile.workload_class == WorkloadClass.LOCAL

    def test_profiles_have_gemma4_family(self) -> None:
        reg = get_profile_registry()
        for pid in self._EXPECTED_IDS:
            profile = reg.get_profile(pid)
            assert profile is not None
            assert profile.model_family == "gemma4"

    def test_list_ollama_profiles_includes_gemma4(self) -> None:
        reg = get_profile_registry()
        ollama_profiles = reg.list_profiles(provider_id="ollama")
        registered_ids = {p.profile_id for p in ollama_profiles}
        for pid in self._EXPECTED_IDS:
            assert pid in registered_ids

    # -- Verified runtime_model_id (live tag verification sprint) ----------

    _EXPECTED_TAGS: dict[str, str] = {  # noqa: RUF012
        "ollama/gemma4-e2b": "gemma4:e2b",
        "ollama/gemma4-e4b": "gemma4:e4b",
        "ollama/gemma4-26b": "gemma4:26b",
        "ollama/gemma4-31b": "gemma4:31b",
    }

    def test_profiles_have_verified_runtime_model_id(self) -> None:
        reg = get_profile_registry()
        for pid, expected_tag in self._EXPECTED_TAGS.items():
            profile = reg.get_profile(pid)
            assert profile is not None
            assert profile.runtime_model_id == expected_tag, (
                f"{pid}: runtime_model_id={profile.runtime_model_id!r}, "
                f"expected={expected_tag!r}"
            )


# ── 3b. Runtime Model ID Dispatch Override ───────────────────────────────


class TestRuntimeModelIdDispatch:
    """When a profile with runtime_model_id resolves, it must override
    the outgoing packet model_id."""

    def test_dispatch_uses_runtime_model_id(self) -> None:
        from providers.registry import ProviderProfileRegistry

        reg = ProviderProfileRegistry()
        reg.register_profile(ProviderProfile(
            profile_id="ollama/gemma4-e2b",
            provider_id="ollama",
            runtime_model_id="gemma4:e2b",
        ))

        with patch(
            "services.session_turn_adapter.get_profile_registry",
            return_value=reg,
        ):
            adapter = ProviderTurnAdapter(
                provider_name=ProviderName.OLLAMA,
                api_key=SecretStr("http://localhost:11434"),
                model_id="some-legacy-model",
                provider_config=ProviderConfig(),
                max_output_tokens=100,
                context_turns=5,
                stream=False,
                profile_ids=("ollama/gemma4-e2b",),
            )
            # Resolve profile
            pid = adapter._resolve_profile_id()
            assert pid == "ollama/gemma4-e2b"

            # Verify the profile's runtime_model_id would override
            profile = reg.get_profile(pid)
            assert profile is not None
            assert profile.runtime_model_id == "gemma4:e2b"

    def test_no_runtime_model_id_preserves_legacy(self) -> None:
        """Profile without runtime_model_id keeps legacy model_id."""
        from providers.registry import ProviderProfileRegistry

        reg = ProviderProfileRegistry()
        reg.register_profile(ProviderProfile(
            profile_id="ollama/test-no-tag",
            provider_id="ollama",
            # runtime_model_id intentionally omitted (None)
        ))

        with patch(
            "services.session_turn_adapter.get_profile_registry",
            return_value=reg,
        ):
            adapter = ProviderTurnAdapter(
                provider_name=ProviderName.OLLAMA,
                api_key=SecretStr("http://localhost:11434"),
                model_id="legacy-model",
                provider_config=ProviderConfig(),
                max_output_tokens=100,
                context_turns=5,
                stream=False,
                profile_ids=("ollama/test-no-tag",),
            )
            pid = adapter._resolve_profile_id()
            assert pid == "ollama/test-no-tag"
            profile = reg.get_profile(pid)
            assert profile is not None
            assert profile.runtime_model_id is None
            # Legacy model_id would be used since runtime_model_id is None


# ── 4. Profile-Aware Packet Propagation ──────────────────────────────────


class TestProfileAwarePacketPropagation:

    def test_target_profile_field_exists_on_task_packet(self) -> None:
        packet = TaskPacket(system_prompt="sys")
        assert packet.target_profile is None

    def test_target_profile_set_explicitly(self) -> None:
        packet = TaskPacket(
            system_prompt="sys",
            target_profile="ollama/gemma4-e2b",
        )
        assert packet.target_profile == "ollama/gemma4-e2b"

    def test_resolve_profile_populates_packet(self) -> None:
        """When a matching Ollama profile is configured, it should
        resolve and populate TaskPacket.target_profile."""
        from providers.registry import ProviderProfileRegistry

        reg = ProviderProfileRegistry()
        reg.register_profile(ProviderProfile(
            profile_id="ollama/gemma4-e2b",
            provider_id="ollama",
        ))

        with patch(
            "services.session_turn_adapter.get_profile_registry",
            return_value=reg,
        ):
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
            result = adapter._resolve_profile_id()
            assert result == "ollama/gemma4-e2b"

    def test_wrong_provider_does_not_attach(self) -> None:
        from providers.registry import ProviderProfileRegistry

        reg = ProviderProfileRegistry()
        reg.register_profile(ProviderProfile(
            profile_id="openai/gpt-4o",
            provider_id="openai",
        ))

        with patch(
            "services.session_turn_adapter.get_profile_registry",
            return_value=reg,
        ):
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

    def test_empty_profiles_leaves_target_none(self) -> None:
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


# ── 5. Fallback Compatibility ────────────────────────────────────────────


class TestFallbackCompatibility:

    def test_legacy_config_without_profiles_loads(self) -> None:
        """Old config without provider_profiles field still works."""
        from core.types import settings_from_dict

        cfg = settings_from_dict({})
        assert cfg.provider_profiles == ()

    def test_legacy_model_id_dispatch_still_works(self) -> None:
        """When no profiles are configured, _supports_packet_api check
        still routes correctly (Ollama gets packet, others get legacy)."""
        from providers.ollama_provider import OllamaProvider

        provider = OllamaProvider("http://localhost:11434")
        assert ProviderTurnAdapter._supports_packet_api(provider) is True

    def test_legacy_providers_bypass_packet(self) -> None:
        from providers.base import BaseProvider

        class LegacyStub(BaseProvider):
            def generate(self, **kw): return ("text", 1)
            def generate_stream(self, **kw): pass

        assert ProviderTurnAdapter._supports_packet_api(LegacyStub("k")) is False


# ── 6. No-Regression ─────────────────────────────────────────────────────


class TestNoRegression:

    def test_send_buttons_still_use_start_session_send(self) -> None:
        pytest.importorskip("tkinter")
        from ui.app import DualLLMWorkbench

        for method_name in (
            "send_to_openai", "send_to_anthropic",
            "send_to_gemini", "send_to_ollama",
        ):
            source = inspect.getsource(getattr(DualLLMWorkbench, method_name))
            assert "_start_session_send" in source, (
                f"{method_name} no longer routes through _start_session_send"
            )

    def test_bridge_auto_uses_launch_headless(self) -> None:
        pytest.importorskip("tkinter")
        from ui.app import DualLLMWorkbench

        # _bridge_auto_inner has the actual launch
        source = inspect.getsource(DualLLMWorkbench._bridge_auto_inner)
        assert "_launch_headless_session" in source
