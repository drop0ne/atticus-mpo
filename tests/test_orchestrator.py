"""tests/test_orchestrator.py — OrchestratorState, TurnPolicy, OrchestratorConfig."""
from __future__ import annotations

from core.types import ProviderName
from services.orchestrator import (
    TURN_POLICY_DESCRIPTIONS,
    TURN_POLICY_LABELS,
    OrchestratorConfig,
    OrchestratorState,
    RunPhase,
    TurnPolicy,
)


class TestTurnPolicy:
    def test_all_policies_have_labels(self) -> None:
        for policy in TurnPolicy:
            assert policy in TURN_POLICY_LABELS
            assert TURN_POLICY_LABELS[policy]

    def test_all_policies_have_descriptions(self) -> None:
        for policy in TurnPolicy:
            assert policy in TURN_POLICY_DESCRIPTIONS
            assert TURN_POLICY_DESCRIPTIONS[policy]

    def test_bridge_policy_value(self) -> None:
        assert TurnPolicy.BRIDGE == "bridge"

    def test_single_policy_value(self) -> None:
        assert TurnPolicy.SINGLE == "single"

    def test_critique_policy_value(self) -> None:
        assert TurnPolicy.CRITIQUE == "critique"


class TestOrchestratorState:
    def test_initial_state_is_idle(self) -> None:
        state = OrchestratorState()
        assert state.phase == RunPhase.IDLE
        assert not state.is_busy()
        assert state.active_provider is None

    def test_on_turn_start_sets_requesting(self) -> None:
        state = OrchestratorState()
        state.on_turn_start(ProviderName.OPENAI)
        assert state.phase == RunPhase.REQUESTING
        assert state.active_provider == ProviderName.OPENAI
        assert state.is_busy()

    def test_on_streaming_sets_streaming(self) -> None:
        state = OrchestratorState()
        state.on_turn_start(ProviderName.ANTHROPIC)
        state.on_streaming()
        assert state.phase == RunPhase.STREAMING
        assert state.is_busy()

    def test_on_turn_complete_increments_counters(self) -> None:
        state = OrchestratorState()
        state.on_turn_start(ProviderName.OPENAI)
        state.on_turn_complete(150)
        assert state.turns_completed == 1
        assert state.total_tokens == 150
        assert state.active_provider is None

    def test_on_turn_complete_accumulates(self) -> None:
        state = OrchestratorState()
        state.on_turn_start(ProviderName.OPENAI)
        state.on_turn_complete(100)
        state.on_turn_start(ProviderName.ANTHROPIC)
        state.on_turn_complete(200)
        assert state.turns_completed == 2
        assert state.total_tokens == 300

    def test_on_stop_sets_stopped(self) -> None:
        state = OrchestratorState()
        state.on_turn_start(ProviderName.OPENAI)
        state.on_stop("stop_phrase")
        assert state.phase == RunPhase.STOPPED
        assert state.stop_reason == "stop_phrase"
        assert not state.is_busy()

    def test_on_error_sets_error(self) -> None:
        state = OrchestratorState()
        state.on_turn_start(ProviderName.OPENAI)
        state.on_error("API key invalid")
        assert state.phase == RunPhase.ERROR
        assert state.last_error == "API key invalid"
        assert not state.is_busy()

    def test_reset_run_clears_fields(self) -> None:
        state = OrchestratorState()
        state.on_turn_start(ProviderName.OPENAI)
        state.on_error("oops")
        state.reset_run()
        assert state.phase == RunPhase.IDLE
        assert state.active_provider is None
        assert state.turns_completed == 0
        assert state.last_error == ""

    def test_status_line_idle(self) -> None:
        state = OrchestratorState()
        assert state.status_line() == "Idle"

    def test_status_line_requesting(self) -> None:
        state = OrchestratorState()
        state.on_turn_start(ProviderName.GEMINI)
        assert "gemini" in state.status_line().lower()

    def test_status_line_stopped(self) -> None:
        state = OrchestratorState()
        state.on_stop("turn_limit")
        assert "turn_limit" in state.status_line()

    def test_status_line_done(self) -> None:
        state = OrchestratorState()
        state.on_turn_complete(42)
        state.phase = RunPhase.DONE
        line = state.status_line()
        assert "1" in line  # turns_completed
        assert "42" in line  # total_tokens

    def test_status_line_error(self) -> None:
        state = OrchestratorState()
        state.on_error("rate limit")
        assert "rate limit" in state.status_line()


class TestOrchestratorConfig:
    def test_defaults(self) -> None:
        cfg = OrchestratorConfig()
        assert cfg.turn_policy == TurnPolicy.BRIDGE
        assert cfg.max_turns == 6
        assert cfg.stop_phrase == "[[STOP]]"

    def test_role_for_known_provider(self) -> None:
        cfg = OrchestratorConfig(
            provider_roles={ProviderName.OPENAI: "Architect"}
        )
        assert cfg.role_for(ProviderName.OPENAI) == "Architect"

    def test_role_for_unknown_provider_falls_back(self) -> None:
        cfg = OrchestratorConfig()
        assert cfg.role_for(ProviderName.GEMINI) == "gemini"
