"""
tests/test_b4_1_regression.py
──────────────────────────────
Regression tests for B4.1 UI Consolidation Patch.

Validates:
A) Settings round-trip: non-default values persist and reload
B) Ollama model round-trip: refresh → select → save → reload → dispatch
C) Active-model display sync: settings change → save → main display matches
D) Provider color map: centralized, all providers covered
E) 1:1 Settings migration checklist: all features present in SettingsDialog
F) Theme baseline: clam theme set before widget creation
"""
from __future__ import annotations

import pytest

from core.types import (
    ProgramSettings,
    ProviderConfig,
    ProviderName,
    settings_from_dict,
    settings_to_storable_dict,
)
from services.viewmodel import ViewConfigInput, WorkbenchViewModel

# ── A) Settings Round-Trip ──────────────────────────────────────────────


class TestSettingsRoundTrip:
    """Verify that non-default settings persist and reload correctly."""

    def test_non_default_values_round_trip(self) -> None:
        """Set 3+ non-default values, serialize, deserialize, assert match."""
        cfg = ProgramSettings(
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
        stored = settings_to_storable_dict(cfg)
        restored = settings_from_dict(stored)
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
        cfg = ProgramSettings(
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
        stored = settings_to_storable_dict(cfg)
        restored = settings_from_dict(stored)
        assert restored.ollama_endpoint == "http://192.168.1.100:11434"
        assert restored.ollama_model == "gemma3:4b"
        assert restored.ollama_system_prompt == "You are a local assistant."
        assert restored.ollama_pcfg.temperature == 0.5
        assert restored.ollama_pcfg.top_p == 0.9
        assert restored.ollama_pcfg.heat_level == "mid"
        assert restored.ollama_pcfg.top_p_level == "wide_safe"

    def test_enabled_providers_round_trip(self) -> None:
        """Provider enable/disable persists correctly."""
        cfg = ProgramSettings(enabled_providers=("openai", "ollama"))
        stored = settings_to_storable_dict(cfg)
        restored = settings_from_dict(stored)
        assert set(restored.enabled_providers) == {"openai", "ollama"}

    def test_spend_limit_round_trip(self) -> None:
        """Spend limit persists as float or None."""
        cfg = ProgramSettings(max_spend_usd=25.50)
        stored = settings_to_storable_dict(cfg)
        restored = settings_from_dict(stored)
        assert restored.max_spend_usd == pytest.approx(25.50)

        cfg_unlimited = ProgramSettings(max_spend_usd=None)
        stored2 = settings_to_storable_dict(cfg_unlimited)
        restored2 = settings_from_dict(stored2)
        assert restored2.max_spend_usd is None

    def test_symbolic_sampling_round_trip(self) -> None:
        """Symbolic heat_level and top_p_level persist correctly."""
        cfg = ProgramSettings(
            openai_pcfg=ProviderConfig(
                temperature=0.7,
                top_p=0.9,
                heat_level="hot_safe",
                top_p_level="default_off",
            ),
        )
        stored = settings_to_storable_dict(cfg)
        restored = settings_from_dict(stored)
        assert restored.openai_pcfg.heat_level == "hot_safe"
        assert restored.openai_pcfg.top_p_level == "default_off"


# ── B) Ollama Model Round-Trip ──────────────────────────────────────────


class TestOllamaModelRoundTrip:
    """Verify Ollama model selection persists through the full pipeline."""

    def test_ollama_model_persists_via_config(self) -> None:
        """Selected Ollama model persists through config_to_storable_dict → config_from_dict."""
        cfg = ProgramSettings(ollama_model="llama3:8b")
        stored = settings_to_storable_dict(cfg)
        assert stored["ollama_model"] == "llama3:8b"
        restored = settings_from_dict(stored)
        assert restored.ollama_model == "llama3:8b"

    def test_ollama_model_same_config_path_as_other_providers(self) -> None:
        """Ollama model uses the same model_for() lookup as other providers."""
        cfg = ProgramSettings(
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
        cfg = ProgramSettings()
        assert cfg.ollama_model == ""
        stored = settings_to_storable_dict(cfg)
        restored = settings_from_dict(stored)
        assert restored.ollama_model == ""


# ── C) Active-Model Display Sync ────────────────────────────────────────


class TestActiveModelDisplaySync:
    """Verify ViewModel config changes reflect in model accessor."""

    def test_apply_config_updates_model(self) -> None:
        """apply_config updates the authoritative config used for dispatch."""
        vm = WorkbenchViewModel()
        new_cfg = ProgramSettings(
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
        pytest.importorskip("tkinter")
        from ui.app import PROVIDER_COLORS
        for provider in ProviderName:
            assert provider.value in PROVIDER_COLORS, f"Missing color for {provider.value}"

    def test_color_entries_have_required_keys(self) -> None:
        pytest.importorskip("tkinter")
        from ui.app import PROVIDER_COLORS
        for provider_val, colors in PROVIDER_COLORS.items():
            assert "active_bg" in colors, f"{provider_val} missing active_bg"
            assert "active_fg" in colors, f"{provider_val} missing active_fg"

    def test_default_colors_exist(self) -> None:
        pytest.importorskip("tkinter")
        from ui.app import DEFAULT_TAB_COLORS
        assert "active_bg" in DEFAULT_TAB_COLORS
        assert "active_fg" in DEFAULT_TAB_COLORS

    def test_colors_are_valid_hex(self) -> None:
        pytest.importorskip("tkinter")
        import re

        from ui.app import DEFAULT_TAB_COLORS, PROVIDER_COLORS
        hex_pattern = re.compile(r"^#[0-9A-Fa-f]{6}$")
        for prov, colors in PROVIDER_COLORS.items():
            for key, val in colors.items():
                assert hex_pattern.match(val), f"{prov}.{key} invalid hex: {val}"
        for key, val in DEFAULT_TAB_COLORS.items():
            assert hex_pattern.match(val), f"default.{key} invalid hex: {val}"


# ── E) 1:1 Settings Migration Checklist ─────────────────────────────────


class TestSettingsMigrationChecklist:
    """Verify SettingsDialog contains ALL required features for legacy parity.

    B4 Corrective: explicit 1:1 migration audit. Each required setting
    must be present in the consolidated SettingsDialog source code.
    """

    @pytest.fixture(autouse=True)
    def _load_source(self) -> None:
        with open("ui/settings_dialog.py", encoding="utf-8") as f:
            self.src = f.read()

    # Provider controls
    def test_provider_enable_toggles(self) -> None:
        for prov in ("openai_enabled_var", "anthropic_enabled_var", "gemini_enabled_var", "ollama_enabled_var"):
            assert prov in self.src, f"Missing provider toggle: {prov}"

    def test_model_selectors(self) -> None:
        for prov in ("openai_model_var", "anthropic_model_var", "gemini_model_var", "ollama_model_var"):
            assert prov in self.src, f"Missing model selector: {prov}"

    def test_refresh_models_buttons(self) -> None:
        assert "_refresh_provider_models" in self.src
        assert "Refresh Models" in self.src

    def test_model_source_labels(self) -> None:
        assert "_model_source_labels" in self.src

    # Sampling controls
    def test_creativity_controls(self) -> None:
        for prov in ("openai_heat_var", "anthropic_heat_var", "gemini_heat_var", "ollama_heat_var"):
            assert prov in self.src, f"Missing creativity control: {prov}"

    def test_sampling_breadth_controls(self) -> None:
        for prov in ("openai_topp_level_var", "anthropic_topp_level_var", "gemini_topp_level_var", "ollama_topp_level_var"):
            assert prov in self.src, f"Missing sampling breadth control: {prov}"

    # Runtime settings
    def test_bridge_starter(self) -> None:
        assert "starter_var" in self.src

    def test_max_tokens(self) -> None:
        assert "max_tokens_var" in self.src

    def test_context_turns(self) -> None:
        assert "context_turns_var" in self.src

    def test_max_bridge_turns(self) -> None:
        assert "auto_turns_var" in self.src

    def test_stop_phrase(self) -> None:
        assert "stop_phrase_var" in self.src

    def test_streaming_toggle(self) -> None:
        assert "stream_var" in self.src

    def test_fallback_provider(self) -> None:
        assert "fallback_provider_var" in self.src

    def test_retry_failed_turn(self) -> None:
        assert "retry_failed_turn_once_var" in self.src

    def test_spend_limit(self) -> None:
        assert "max_spend_var" in self.src

    def test_turn_policy(self) -> None:
        assert "turn_policy_var" in self.src

    def test_routing_mode(self) -> None:
        assert "routing_mode_var" in self.src

    def test_memory_pack(self) -> None:
        assert "active_pack_var" in self.src

    # API keys/endpoints
    def test_api_keys(self) -> None:
        for key_var in ("openai_key_var", "anthropic_key_var", "gemini_key_var"):
            assert key_var in self.src, f"Missing API key field: {key_var}"

    def test_ollama_endpoint(self) -> None:
        assert "ollama_endpoint_var" in self.src

    # Prompts and objective
    def test_objective(self) -> None:
        assert "_txt_objective" in self.src or "_draft_objective" in self.src

    def test_base_prompts(self) -> None:
        for txt in ("_txt_openai", "_txt_anthropic", "_txt_gemini", "_txt_ollama"):
            assert txt in self.src, f"Missing base prompt widget: {txt}"

    def test_provider_order(self) -> None:
        assert "_order_listbox" in self.src
        assert "_move_provider_up" in self.src
        assert "_move_provider_down" in self.src

    # Actions
    def test_clear_prompts_action(self) -> None:
        assert "_clear_prompts" in self.src

    def test_restore_defaults_action(self) -> None:
        assert "_restore_default_prompts" in self.src

    def test_save_profile_action(self) -> None:
        assert "_save_profile" in self.src

    def test_load_profile_action(self) -> None:
        assert "_load_profile" in self.src


# ── F) Theme Baseline ───────────────────────────────────────────────────


class TestThemeBaseline:
    """Verify clam theme is set before widgets for tab styling to work."""

    def test_clam_theme_in_coastal_theme(self) -> None:
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert 'theme_use("clam")' in src

    def test_style_map_for_selected_tabs(self) -> None:
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert "style.map(" in src
        assert '"selected"' in src or "'selected'" in src

    def test_theme_before_widget_creation(self) -> None:
        """_apply_coastal_theme (which sets clam) must be called before _build_ui."""
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        # Verify the init/startup calls _apply_coastal_theme before _build_ui
        theme_call_pos = src.index("self._apply_coastal_theme()")
        build_call_pos = src.index("self._build_ui()")
        assert theme_call_pos < build_call_pos, (
            "_apply_coastal_theme (which sets clam theme) must be called before _build_ui"
        )
