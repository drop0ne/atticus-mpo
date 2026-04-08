"""
tests/test_b4_1_regression.py
──────────────────────────────
Regression tests for B4.1 UI Consolidation Patch.

Validates:
A) Settings round-trip: non-default values persist and reload
B) Ollama model round-trip: refresh → select → save → reload → dispatch
C) Active-model display sync: settings change → save → main display matches
D) Provider color map: centralized, all providers covered
"""
from __future__ import annotations

import pytest
from dataclasses import replace

from core.types import (
    AppConfig,
    ProviderConfig,
    ProviderName,
    SecretStr,
    config_from_dict,
    config_to_storable_dict,
)
from services.viewmodel import ViewConfigInput, WorkbenchViewModel


# ── A) Settings Round-Trip ──────────────────────────────────────────────


class TestSettingsRoundTrip:
    """Verify that non-default settings persist and reload correctly."""

    def test_non_default_values_round_trip(self) -> None:
        """Set 3+ non-default values, serialize, deserialize, assert match."""
        cfg = AppConfig(
            openai_model="gpt-5-mini",
            anthropic_model="claude-opus-4-6",
            gemini_model="gemini-3-pro-preview",
            max_output_tokens=4096,
            context_turns=50,
            stop_phrase="[[HALT]]",
            stream=False,
            turn_policy="single",
            routing_mode="manual",
        )
        stored = config_to_storable_dict(cfg)
        restored = config_from_dict(stored)
        assert restored.openai_model == "gpt-5-mini"
        assert restored.anthropic_model == "claude-opus-4-6"
        assert restored.gemini_model == "gemini-3-pro-preview"
        assert restored.max_output_tokens == 4096
        assert restored.context_turns == 50
        assert restored.stop_phrase == "[[HALT]]"
        assert restored.stream is False
        assert restored.turn_policy == "single"
        assert restored.routing_mode == "manual"

    def test_ollama_settings_round_trip(self) -> None:
        """Ollama-specific settings persist through the same path."""
        cfg = AppConfig(
            ollama_endpoint="http://192.168.1.100:11434",
            ollama_model="gemma3:4b",
            ollama_system_prompt="You are a local assistant.",
            ollama_pcfg=ProviderConfig(
                temperature=0.5,
                top_p=0.9,
                heat_level="mid",
                top_p_level="wide_safe",
            ),
        )
        stored = config_to_storable_dict(cfg)
        restored = config_from_dict(stored)
        assert restored.ollama_endpoint == "http://192.168.1.100:11434"
        assert restored.ollama_model == "gemma3:4b"
        assert restored.ollama_system_prompt == "You are a local assistant."
        assert restored.ollama_pcfg.temperature == 0.5
        assert restored.ollama_pcfg.top_p == 0.9
        assert restored.ollama_pcfg.heat_level == "mid"
        assert restored.ollama_pcfg.top_p_level == "wide_safe"

    def test_enabled_providers_round_trip(self) -> None:
        """Provider enable/disable persists correctly."""
        cfg = AppConfig(enabled_providers=("openai", "ollama"))
        stored = config_to_storable_dict(cfg)
        restored = config_from_dict(stored)
        assert set(restored.enabled_providers) == {"openai", "ollama"}

    def test_spend_limit_round_trip(self) -> None:
        """Spend limit persists as float or None."""
        cfg = AppConfig(max_spend_usd=25.50)
        stored = config_to_storable_dict(cfg)
        restored = config_from_dict(stored)
        assert restored.max_spend_usd == pytest.approx(25.50)

        cfg_unlimited = AppConfig(max_spend_usd=None)
        stored2 = config_to_storable_dict(cfg_unlimited)
        restored2 = config_from_dict(stored2)
        assert restored2.max_spend_usd is None

    def test_symbolic_sampling_round_trip(self) -> None:
        """Symbolic heat_level and top_p_level persist correctly."""
        cfg = AppConfig(
            openai_pcfg=ProviderConfig(
                temperature=0.7,
                top_p=0.9,
                heat_level="hot_safe",
                top_p_level="default_off",
            ),
        )
        stored = config_to_storable_dict(cfg)
        restored = config_from_dict(stored)
        assert restored.openai_pcfg.heat_level == "hot_safe"
        assert restored.openai_pcfg.top_p_level == "default_off"


# ── B) Ollama Model Round-Trip ──────────────────────────────────────────


class TestOllamaModelRoundTrip:
    """Verify Ollama model selection persists through the full pipeline."""

    def test_ollama_model_persists_via_config(self) -> None:
        """Selected Ollama model persists through config_to_storable_dict → config_from_dict."""
        cfg = AppConfig(ollama_model="llama3:8b")
        stored = config_to_storable_dict(cfg)
        assert stored["ollama_model"] == "llama3:8b"
        restored = config_from_dict(stored)
        assert restored.ollama_model == "llama3:8b"

    def test_ollama_model_same_config_path_as_other_providers(self) -> None:
        """Ollama model uses the same model_for() lookup as other providers."""
        cfg = AppConfig(
            openai_model="gpt-5.4",
            anthropic_model="claude-sonnet-4-6",
            ollama_model="gemma3:4b",
        )
        assert cfg.model_for(ProviderName.OPENAI) == "gpt-5.4"
        assert cfg.model_for(ProviderName.ANTHROPIC) == "claude-sonnet-4-6"
        assert cfg.model_for(ProviderName.OLLAMA) == "gemma3:4b"

    def test_ollama_model_in_viewmodel_build_config(self) -> None:
        """ViewModel.build_config preserves Ollama model from ViewConfigInput."""
        vm = WorkbenchViewModel()
        raw = ViewConfigInput(ollama_model="phi3:latest")
        cfg = vm.build_config(raw)
        assert cfg.ollama_model == "phi3:latest"

    def test_empty_ollama_model_defaults_to_empty_string(self) -> None:
        """No Ollama model selected → empty string, not None or placeholder."""
        cfg = AppConfig()
        assert cfg.ollama_model == ""
        stored = config_to_storable_dict(cfg)
        restored = config_from_dict(stored)
        assert restored.ollama_model == ""


# ── C) Active-Model Display Sync ────────────────────────────────────────


class TestActiveModelDisplaySync:
    """Verify ViewModel config changes reflect in model accessor."""

    def test_apply_config_updates_model(self) -> None:
        """apply_config updates the authoritative config used for dispatch."""
        vm = WorkbenchViewModel()
        new_cfg = AppConfig(
            openai_model="gpt-5-mini",
            ollama_model="mistral:7b",
        )
        vm.apply_config(new_cfg)
        assert vm.config.openai_model == "gpt-5-mini"
        assert vm.config.ollama_model == "mistral:7b"
        assert vm.config.model_for(ProviderName.OPENAI) == "gpt-5-mini"
        assert vm.config.model_for(ProviderName.OLLAMA) == "mistral:7b"

    def test_build_config_updates_vm_config(self) -> None:
        """build_config sets vm.config as a side effect — main display reads from it."""
        vm = WorkbenchViewModel()
        raw = ViewConfigInput(
            openai_model="gpt-5.4",
            anthropic_model="claude-opus-4-6",
            ollama_model="gemma3:4b",
        )
        cfg = vm.build_config(raw)
        # ViewModel.config should be the SAME object returned
        assert vm.config is cfg
        assert vm.config.model_for(ProviderName.OLLAMA) == "gemma3:4b"


# ── D) Provider Color Map ───────────────────────────────────────────────


class TestProviderColorMap:
    """Verify centralized provider color map is complete and well-formed."""

    def test_all_providers_have_colors(self) -> None:
        from ui.app import PROVIDER_COLORS
        for provider in ProviderName:
            assert provider.value in PROVIDER_COLORS, f"Missing color for {provider.value}"

    def test_color_entries_have_required_keys(self) -> None:
        from ui.app import PROVIDER_COLORS
        for provider_val, colors in PROVIDER_COLORS.items():
            assert "active_bg" in colors, f"{provider_val} missing active_bg"
            assert "active_fg" in colors, f"{provider_val} missing active_fg"

    def test_default_colors_exist(self) -> None:
        from ui.app import DEFAULT_TAB_COLORS
        assert "active_bg" in DEFAULT_TAB_COLORS
        assert "active_fg" in DEFAULT_TAB_COLORS

    def test_colors_are_valid_hex(self) -> None:
        from ui.app import PROVIDER_COLORS, DEFAULT_TAB_COLORS
        import re
        hex_pattern = re.compile(r"^#[0-9A-Fa-f]{6}$")
        for prov, colors in PROVIDER_COLORS.items():
            for key, val in colors.items():
                assert hex_pattern.match(val), f"{prov}.{key} invalid hex: {val}"
        for key, val in DEFAULT_TAB_COLORS.items():
            assert hex_pattern.match(val), f"default.{key} invalid hex: {val}"
