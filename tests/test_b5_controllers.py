"""
tests/test_b5_controllers.py
──────────────────────────────
Tests for B5 Sprint: Settings / State / Catalog Consolidation.

Validates:
- ProgramSettings rename (AppConfig → ProgramSettings)
- ProgramState lifecycle (boot-singleton, session reset, run-state)
- SettingsController (load, draft, commit, normalize)
- StateController (session transitions, counters, auto-bridge)
- CatalogController (refresh, fallback, per-provider state)
"""
from __future__ import annotations

import pytest
from dataclasses import replace

from core.types import (
    ProgramSettings,
    ProgramState,
    ProviderName,
    SecretStr,
    SessionInfo,
    Turn,
    Speaker,
    Role,
    settings_to_storable_dict,
    settings_from_dict,
)
from services.settings_controller import SettingsController
from services.state_controller import StateController
from services.catalog_controller import CatalogController, ProviderCatalogState


# ── ProgramSettings (rename validation) ────────────────────────────────


class TestProgramSettings:
    """Validate that ProgramSettings is the sole authority."""

    def test_default_construction(self) -> None:
        ps = ProgramSettings()
        assert ps.openai_model == "gpt-5.4"
        assert ps.anthropic_model == "claude-sonnet-4-6"
        assert ps.gemini_model == "gemini-2.5-flash"

    def test_key_for_provider(self) -> None:
        ps = ProgramSettings(openai_key=SecretStr("test-key"))
        assert ps.key_for(ProviderName.OPENAI).get_secret() == "test-key"

    def test_model_for_provider(self) -> None:
        ps = ProgramSettings(ollama_model="llama3")
        assert ps.model_for(ProviderName.OLLAMA) == "llama3"

    def test_settings_to_storable_roundtrip(self) -> None:
        ps = ProgramSettings(
            openai_key=SecretStr("oai"),
            objective="test obj",
            max_output_tokens=2000,
        )
        stored = settings_to_storable_dict(ps)
        restored = settings_from_dict(stored)
        assert restored.objective == "test obj"
        assert restored.max_output_tokens == 2000

    def test_frozen_immutability(self) -> None:
        ps = ProgramSettings()
        with pytest.raises(AttributeError):
            ps.openai_model = "changed"  # type: ignore[misc]


# ── ProgramState ────────────────────────────────────────────────────────


class TestProgramState:
    """Validate ProgramState lifecycle semantics."""

    def test_default_construction(self) -> None:
        state = ProgramState()
        assert state.status == "Idle"
        assert state.selected_session_id is None
        assert state.total_tokens == 0
        assert not state.request_in_flight
        assert not state.auto_running

    def test_reset_for_new_session(self) -> None:
        state = ProgramState(
            total_tokens=1000,
            total_cost_usd=5.0,
            request_in_flight=True,
            auto_running=True,
        )
        state.reset_for_new_session()
        assert state.total_tokens == 0
        assert state.total_cost_usd == 0.0
        assert not state.request_in_flight
        assert not state.auto_running

    def test_on_stop_requested(self) -> None:
        state = ProgramState(auto_running=True, auto_remaining=5)
        state.on_stop_requested()
        assert not state.auto_running
        assert state.auto_remaining == 0
        assert state.stop_requested
        assert state.status == "Stopped."

    def test_mark_idle(self) -> None:
        state = ProgramState(
            request_in_flight=True,
            status="Requesting openai…",
        )
        state.mark_idle()
        assert not state.request_in_flight
        assert state.status == "Idle"

    def test_mark_idle_preserves_non_request_status(self) -> None:
        state = ProgramState(
            request_in_flight=True,
            status="Some other status",
        )
        state.mark_idle()
        assert not state.request_in_flight
        assert state.status == "Some other status"

    def test_mutable_lifecycle(self) -> None:
        """ProgramState is mutable (not frozen) — created once, mutated in place."""
        state = ProgramState()
        state.selected_session_id = "sess-1"
        state.total_tokens = 500
        assert state.selected_session_id == "sess-1"
        assert state.total_tokens == 500


# ── SettingsController ──────────────────────────────────────────────────


class TestSettingsController:
    """Validate SettingsController draft/commit/normalize."""

    def test_create_draft_is_independent(self) -> None:
        ctrl = SettingsController()
        ctrl.update(ProgramSettings(objective="original"))
        draft = ctrl.create_draft()
        assert draft.objective == "original"
        # Draft is a separate instance
        ctrl.update(ProgramSettings(objective="changed"))
        assert draft.objective == "original"

    def test_commit_draft_updates_authority(self) -> None:
        ctrl = SettingsController()
        ctrl.update(ProgramSettings(objective="old"))
        draft = replace(ctrl.create_draft(), objective="new")
        ctrl.commit_draft(draft)
        assert ctrl.settings.objective == "new"
        assert ctrl.dirty

    def test_normalize_clamps_max_tokens(self) -> None:
        ps = ProgramSettings(max_output_tokens=0)
        normalized = SettingsController.normalize(ps)
        assert normalized.max_output_tokens == 1

    def test_normalize_clamps_context_turns(self) -> None:
        ps = ProgramSettings(context_turns=-5)
        normalized = SettingsController.normalize(ps)
        assert normalized.context_turns == 1

    def test_normalize_empty_providers_defaults_to_openai(self) -> None:
        ps = ProgramSettings(enabled_providers=())
        normalized = SettingsController.normalize(ps)
        assert ProviderName.OPENAI.value in normalized.enabled_providers

    def test_normalize_filters_invalid_providers(self) -> None:
        ps = ProgramSettings(enabled_providers=("openai", "invalid_provider"))
        normalized = SettingsController.normalize(ps)
        assert "invalid_provider" not in normalized.enabled_providers
        assert "openai" in normalized.enabled_providers

    def test_dirty_tracking(self) -> None:
        ctrl = SettingsController()
        assert not ctrl.dirty
        ctrl.update(ProgramSettings())
        assert ctrl.dirty


# ── StateController ─────────────────────────────────────────────────────


class TestStateController:
    """Validate StateController session and run-state transitions."""

    def _make_session(self, name: str = "test") -> SessionInfo:
        return SessionInfo(
            id="sess-1",
            name=name,
            objective="test",
            created_at="2026-01-01",
            updated_at="2026-01-01",
        )

    def test_on_session_created(self) -> None:
        ctrl = StateController()
        ctrl.state.total_tokens = 1000
        ctrl.on_session_created(self._make_session())
        assert ctrl.state.selected_session_id == "sess-1"
        assert ctrl.state.total_tokens == 0
        assert "New session" in ctrl.state.status

    def test_on_session_loaded(self) -> None:
        ctrl = StateController()
        session = SessionInfo(
            id="sess-2",
            name="loaded",
            objective="obj",
            created_at="2026-01-01",
            updated_at="2026-01-01",
            total_tokens=500,
            total_output_tokens=300,
        )
        turns = [
            Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="hi", token_count=50),
        ]
        ctrl.on_session_loaded(session, turns)
        assert ctrl.state.selected_session_id == "sess-2"
        assert ctrl.state.total_tokens == 500
        assert "Loaded" in ctrl.state.status

    def test_begin_request(self) -> None:
        ctrl = StateController()
        ctrl.begin_request(ProviderName.ANTHROPIC)
        assert ctrl.state.request_in_flight
        assert ctrl.state.last_provider == ProviderName.ANTHROPIC
        assert "anthropic" in ctrl.state.status.lower()

    def test_on_error(self) -> None:
        ctrl = StateController()
        ctrl.state.auto_running = True
        ctrl.on_error(ProviderName.OPENAI, "timeout")
        assert not ctrl.state.request_in_flight
        assert not ctrl.state.auto_running
        assert "error" in ctrl.state.status.lower()

    def test_auto_bridge_lifecycle(self) -> None:
        ctrl = StateController()
        ctrl.start_auto_bridge(5)
        assert ctrl.state.auto_running
        assert ctrl.state.auto_remaining == 5
        ctrl.decrement_auto_remaining()
        assert ctrl.state.auto_remaining == 4
        ctrl.halt_auto()
        assert not ctrl.state.auto_running
        assert ctrl.state.auto_remaining == 0

    def test_counter_updates(self) -> None:
        ctrl = StateController()
        ctrl.add_tokens(100)
        ctrl.add_input_tokens(50)
        ctrl.add_output_tokens(50)
        ctrl.add_cost(0.001)
        assert ctrl.state.total_tokens == 100
        assert ctrl.state.total_input_tokens == 50
        assert ctrl.state.total_output_tokens == 50
        assert ctrl.state.total_cost_usd == pytest.approx(0.001)


# ── CatalogController ──────────────────────────────────────────────────


class TestCatalogController:
    """Validate CatalogController catalog management."""

    def test_get_fallback_models_openai(self) -> None:
        ctrl = CatalogController()
        result = ctrl.get_fallback_models(ProviderName.OPENAI)
        assert len(result.models) > 0
        assert result.source.value == "fallback"

    def test_get_fallback_models_ollama_is_empty(self) -> None:
        """B5 requirement: Ollama fallback must be empty — no fake models."""
        ctrl = CatalogController()
        result = ctrl.get_fallback_models(ProviderName.OLLAMA)
        assert len(result.models) == 0

    def test_get_catalog_returns_default_state(self) -> None:
        ctrl = CatalogController()
        state = ctrl.get_catalog(ProviderName.OPENAI)
        assert isinstance(state, ProviderCatalogState)
        assert state.source.value == "fallback"

    def test_catalog_state_after_fallback(self) -> None:
        ctrl = CatalogController()
        ctrl.get_fallback_models(ProviderName.ANTHROPIC)
        state = ctrl.get_catalog(ProviderName.ANTHROPIC)
        assert len(state.models) > 0

    def test_get_model_option(self) -> None:
        ctrl = CatalogController()
        option = ctrl.get_model_option(ProviderName.OPENAI, "gpt-5.4")
        assert option.model_id == "gpt-5.4"

    def test_refresh_all_returns_all_providers(self) -> None:
        ctrl = CatalogController()
        results = ctrl.refresh_all(keys={})
        assert ProviderName.OPENAI in results
        assert ProviderName.ANTHROPIC in results
        assert ProviderName.GEMINI in results
        assert ProviderName.OLLAMA in results
