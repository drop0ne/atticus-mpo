"""Headless tests for WorkbenchViewModel."""
from __future__ import annotations

from dataclasses import replace

from core.types import ProviderName, Role, SessionInfo, Speaker, Turn
from services.orchestrator import TurnPolicy
from services.viewmodel import ViewConfigInput, WorkbenchViewModel


class TestWorkbenchViewModel:
    def test_view_input_defaults_openai_to_gpt54(self) -> None:
        raw = ViewConfigInput()
        assert raw.openai_model == "gpt-5.4"

    def test_build_config_gathers_and_normalizes(self) -> None:
        vm = WorkbenchViewModel()
        cfg = vm.build_config(
            ViewConfigInput(
                openai_key="  oaikey  ",
                anthropic_key=" antkey ",
                openai_model=" gpt-4o-mini ",
                anthropic_model=" claude-test ",
                gemini_key=" gemkey ",
                gemini_model=" gemini-test ",
                objective="  build tools  ",
                openai_system_prompt=" openai sys ",
                anthropic_system_prompt=" anthropic sys ",
                gemini_system_prompt=" gemini sys ",
                starter_provider="anthropic",
                max_output_tokens=2048,
                context_turns=42,
                stop_phrase="[[STOP]]",
                stream=False,
                code_runner_enabled=True,
                openai_temperature=0.734,
                anthropic_temperature=0.215,
                gemini_temperature=0.401,
                openai_top_p=0.991,
                anthropic_top_p=0.333,
                gemini_top_p=0.888,
                openai_temperature_enabled=False,
                anthropic_temperature_enabled=True,
                gemini_temperature_enabled=True,
                openai_top_p_enabled=True,
                anthropic_top_p_enabled=False,
                gemini_top_p_enabled=False,
                active_plugins=["echo", "word_count"],
                fallback_provider="gemini",
                retry_failed_turn_once=True,
            )
        )
        assert cfg.openai_key.get_secret() == "oaikey"
        assert cfg.anthropic_key.get_secret() == "antkey"
        assert cfg.gemini_key.get_secret() == "gemkey"
        assert cfg.openai_model == "gpt-4o-mini"
        assert cfg.anthropic_model == "claude-test"
        assert cfg.gemini_model == "gemini-test"
        assert cfg.objective == "build tools"
        assert cfg.starter_provider == ProviderName.ANTHROPIC
        assert cfg.stream is False
        assert cfg.code_runner_enabled is True
        assert cfg.openai_pcfg.temperature == 0.73
        assert cfg.anthropic_pcfg.top_p == 0.33
        assert cfg.gemini_pcfg.temperature == 0.4
        assert cfg.openai_pcfg.temperature_enabled is False
        assert cfg.openai_pcfg.top_p_enabled is True
        assert cfg.anthropic_pcfg.top_p_enabled is False
        assert cfg.active_plugins == ("echo", "word_count")
        assert cfg.fallback_provider == ProviderName.GEMINI
        assert cfg.retry_failed_turn_once is True


    def test_build_config_passes_enabled_providers(self) -> None:
        vm = WorkbenchViewModel()
        cfg = vm.build_config(ViewConfigInput(enabled_providers=["openai", "anthropic"]))
        assert cfg.enabled_providers == ("openai", "anthropic")

    def test_session_selection_state(self) -> None:
        vm = WorkbenchViewModel()
        sessions = [
            SessionInfo(id="1", name="one", objective="obj1", created_at="t1", updated_at="t1"),
            SessionInfo(id="2", name="two", objective="obj2", created_at="t2", updated_at="t2"),
        ]
        vm.set_sessions(sessions)
        selected = vm.select_session_index(1)
        assert selected is not None
        assert selected.id == "2"
        assert vm.selected_session_id == "2"
        assert vm.selected_session() is not None
        assert vm.selected_session().name == "two"

    def test_auto_bridge_state_machine_and_stop_phrase(self) -> None:
        vm = WorkbenchViewModel()
        vm.start_auto_bridge(3)
        vm.begin_request(ProviderName.OPENAI)
        decision = vm.on_provider_success(ProviderName.OPENAI, "normal reply", 11, "[[STOP]]")
        assert decision.continue_auto is True
        assert decision.next_provider == ProviderName.ANTHROPIC
        assert vm.auto_running is True
        assert vm.auto_remaining == 2

        vm.begin_request(ProviderName.ANTHROPIC)
        stopped = vm.on_provider_success(ProviderName.ANTHROPIC, "[[STOP]] done", 7, "[[STOP]]")
        assert stopped.halted is True
        assert stopped.continue_auto is False
        assert vm.auto_running is False
        assert vm.auto_remaining == 0
        assert vm.status.startswith("Stop phrase")

    def test_stop_and_idle_transitions(self) -> None:
        vm = WorkbenchViewModel()
        vm.begin_request(ProviderName.OPENAI)
        assert vm.request_in_flight is True
        vm.on_stop_requested()
        assert vm.stop_requested is True
        assert vm.auto_running is False
        assert vm.status == "Stopped."
        vm.mark_idle()
        assert vm.request_in_flight is False
        assert vm.stop_requested is False

    def test_session_loaded_updates_token_total_and_objective(self) -> None:
        vm = WorkbenchViewModel()
        session = SessionInfo(
            id="s1",
            name="alpha",
            objective="objective x",
            created_at="t",
            updated_at="t",
            total_tokens=12,
            total_input_tokens=21,
            total_output_tokens=12,
            total_cost_usd=0.3456,
        )
        turns = [
            Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="a", token_count=5),
            Turn(speaker=Speaker.ANTHROPIC, role=Role.ASSISTANT, text="b", token_count=7),
        ]
        vm.on_session_loaded(session, turns)
        assert vm.selected_session_id == "s1"
        assert vm.total_tokens == 12
        assert vm.total_input_tokens == 21
        assert vm.total_output_tokens == 12
        assert abs(vm.total_cost_usd - 0.3456) < 1e-9
        assert vm.config.objective == "objective x"

    # ── memory cell / pack tests ─────────────────────────────────────────

    def test_apply_pack_sets_pack_id_and_active_cells(self) -> None:
        vm = WorkbenchViewModel()
        vm.apply_pack("engineering_standard")
        assert vm.config.active_pack_id == "engineering_standard"
        assert len(vm.config.active_memory_cells) > 0

    def test_apply_pack_unknown_id_is_noop(self) -> None:
        vm = WorkbenchViewModel()
        original_pack = vm.config.active_pack_id
        vm.apply_pack("unknown_pack_xyz")
        # Unknown pack → early return, state unchanged
        assert vm.config.active_pack_id == original_pack

    def test_apply_pack_none_does_not_crash(self) -> None:
        vm = WorkbenchViewModel()
        vm.apply_pack(None)  # type: ignore[arg-type]
        # Should not crash — get_cell_pack returns None, early return

    def test_recompile_prompts_populates_all_providers(self) -> None:
        vm = WorkbenchViewModel()
        vm.recompile_prompts()
        for p in ProviderName:
            assert p.value in vm.compiled_prompts

    def test_get_compiled_prompt_returns_nonempty_for_openai(self) -> None:
        vm = WorkbenchViewModel()
        prompt = vm.get_compiled_prompt(ProviderName.OPENAI)
        assert isinstance(prompt, str)
        assert len(prompt) > 0

    def test_active_pack_name_returns_display_name(self) -> None:
        vm = WorkbenchViewModel()
        vm.apply_pack("engineering_standard")
        assert vm.active_pack_name() == "Engineering Standard"

    def test_active_pack_name_none_returns_custom(self) -> None:
        vm = WorkbenchViewModel()
        vm.config = replace(vm.config, active_pack_id=None)
        assert vm.active_pack_name() == "Custom"

    # ── orchestrator config / turn policy tests ──────────────────────────

    def test_orchestrator_config_reads_turn_policy(self) -> None:
        vm = WorkbenchViewModel()
        vm.set_turn_policy(TurnPolicy.CRITIQUE)
        orch = vm.orchestrator_config()
        assert orch.turn_policy == TurnPolicy.CRITIQUE

    def test_orchestrator_config_single_policy_preserves_value(self) -> None:
        vm = WorkbenchViewModel()
        vm.set_turn_policy(TurnPolicy.SINGLE)
        orch = vm.orchestrator_config()
        assert orch.turn_policy == TurnPolicy.SINGLE

    def test_orchestrator_config_max_turns_from_build_config(self) -> None:
        vm = WorkbenchViewModel()
        vm.build_config(ViewConfigInput(auto_turns=12))
        orch = vm.orchestrator_config()
        assert orch.max_turns == 12

    def test_build_config_syncs_turn_policy(self) -> None:
        vm = WorkbenchViewModel()
        vm.build_config(ViewConfigInput(turn_policy=TurnPolicy.CRITIQUE.value))
        assert vm.orchestrator.turn_policy == TurnPolicy.CRITIQUE

    def test_set_turn_policy_updates_orchestrator_state(self) -> None:
        vm = WorkbenchViewModel()
        assert vm.orchestrator.turn_policy == TurnPolicy.BRIDGE  # default
        vm.set_turn_policy(TurnPolicy.SINGLE)
        assert vm.orchestrator.turn_policy == TurnPolicy.SINGLE

    # ── session pack restore tests ───────────────────────────────────────

    def test_session_loaded_restores_pack(self) -> None:
        vm = WorkbenchViewModel()
        session = SessionInfo(
            id="s1", name="test", objective="obj",
            created_at="t", updated_at="t",
            active_pack_id="strict_engineering",
        )
        vm.on_session_loaded(session, [])
        assert vm.config.active_pack_id == "strict_engineering"

    def test_session_created_restores_pack(self) -> None:
        vm = WorkbenchViewModel()
        session = SessionInfo(
            id="s1", name="test", objective="obj",
            created_at="t", updated_at="t",
            active_pack_id="bridge_critic",
        )
        vm.on_session_created(session)
        assert vm.config.active_pack_id == "bridge_critic"


    def test_bridge_stop_consensus_requires_all_participants(self) -> None:
        vm = WorkbenchViewModel()
        vm.start_auto_bridge(3)
        participants = [ProviderName.OPENAI, ProviderName.ANTHROPIC]
        first = vm.on_provider_success(ProviderName.OPENAI, "[[STOP]] done", 5, "[[STOP]]", participants)
        assert first.halted is False
        assert vm.bridge_stop_providers == {"openai"}
        second = vm.on_provider_success(ProviderName.ANTHROPIC, "[[STOP]] done", 4, "[[STOP]]", participants)
        assert second.halted is True
        assert second.reason == "consensus_stop"
