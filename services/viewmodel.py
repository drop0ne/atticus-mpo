"""
services/viewmodel.py
─────────────────────
UI-facing state model for Atticus.

Purpose:
- hold UI-observable state without any Tkinter dependency
- translate raw widget values into typed ProgramSettings
- own session-selection state and auto-bridge state transitions
"""
from __future__ import annotations

import contextlib
from dataclasses import dataclass, field, replace

from core.logging_config import get_logger
from core.memory_cells import (
    CellPack,
    MemoryCell,
    compile_system_prompt,
    get_cell_pack,
    list_cell_packs,
    list_memory_cells,
)
from core.trace_context import trace_fields
from core.types import (
    ProgramSettings,
    ProviderConfig,
    ProviderName,
    SecretStr,
    SessionInfo,
    Turn,
    parse_optional_nonnegative_float,
)
from services.orchestrator import OrchestratorConfig, OrchestratorState, TurnPolicy

log = get_logger("viewmodel")


@dataclass(slots=True)
class ViewConfigInput:
    openai_key: str = ""
    anthropic_key: str = ""
    gemini_key: str = ""
    openai_model: str = "gpt-5.4"
    anthropic_model: str = "claude-sonnet-4-6"
    gemini_model: str = "gemini-2.5-flash"
    objective: str = ""
    openai_system_prompt: str = ""
    anthropic_system_prompt: str = ""
    gemini_system_prompt: str = ""
    starter_provider: str = ProviderName.OPENAI.value
    max_output_tokens: int = 1200
    context_turns: int = 20
    auto_turns: int = 6
    stop_phrase: str = "[[STOP]]"
    stream: bool = True
    code_runner_enabled: bool = False
    openai_temperature: float = 0.2
    anthropic_temperature: float = 0.2
    gemini_temperature: float = 0.2
    openai_top_p: float = 1.0
    anthropic_top_p: float = 0.99
    gemini_top_p: float = 0.95
    openai_temperature_enabled: bool = True
    anthropic_temperature_enabled: bool = True
    gemini_temperature_enabled: bool = True
    openai_top_p_enabled: bool = False
    anthropic_top_p_enabled: bool = False
    gemini_top_p_enabled: bool = False
    ollama_model: str = ""
    ollama_temperature: float = 0.7
    ollama_top_p: float = 0.95
    ollama_temperature_enabled: bool = True
    ollama_top_p_enabled: bool = False
    ollama_system_prompt: str = ""
    ollama_endpoint: str = "http://localhost:11434"
    active_plugins: list[str] = field(default_factory=list)
    active_memory_cells: list[str] = field(default_factory=list)
    active_pack_id: str | None = "engineering_standard"
    enabled_providers: list[str] = field(
        default_factory=lambda: ["openai", "anthropic", "gemini"]
    )
    participant_order: list[str] = field(
        default_factory=lambda: ["openai", "anthropic", "gemini"]
    )
    turn_policy: str = TurnPolicy.BRIDGE.value
    routing_mode: str = "round_robin"
    fallback_provider: str = "disabled"
    retry_failed_turn_once: bool = False
    max_spend_usd: str = ""  # raw string from UI; parsed on save


def _safe_parse_spend(raw_value: str) -> float | None:
    """Parse max_spend_usd from UI string safely. Returns None on blank/invalid."""
    try:
        return parse_optional_nonnegative_float(raw_value)
    except (TypeError, ValueError):
        return None


@dataclass(slots=True)
class AutoBridgeDecision:
    continue_auto: bool
    halted: bool
    next_provider: ProviderName | None = None
    reason: str | None = None


@dataclass(slots=True)
class WorkbenchViewModel:
    config: ProgramSettings = field(default_factory=ProgramSettings)
    sessions: list[SessionInfo] = field(default_factory=list)
    selected_session_index: int | None = None
    selected_session_id: str | None = None
    status: str = "Idle"
    total_tokens: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_usd: float = 0.0
    total_tts_input_tokens: int = 0
    total_tts_cost_usd: float = 0.0
    auto_running: bool = False
    auto_remaining: int = 0
    request_in_flight: bool = False
    stop_requested: bool = False
    last_provider: ProviderName | None = None
    bridge_stop_providers: set[str] = field(default_factory=set)
    orchestrator: OrchestratorState = field(default_factory=OrchestratorState)
    compiled_prompts: dict[str, str] = field(default_factory=dict)  # provider -> system_prompt
    max_bridge_turns: int = 6

    def apply_config(self, cfg: ProgramSettings) -> None:
        log.debug(
            "apply_config: providers=%d stream=%s policy=%s objective_len=%d  %s",
            len(cfg.enabled_providers), cfg.stream, cfg.turn_policy,
            len(cfg.objective), trace_fields(),
        )
        self.config = cfg

    def build_config(self, raw: ViewConfigInput) -> ProgramSettings:
        try:
            starter = ProviderName(raw.starter_provider)
        except ValueError:
            starter = ProviderName.OPENAI

        fallback_provider: ProviderName | None = None
        if raw.fallback_provider and raw.fallback_provider != "disabled":
            with contextlib.suppress(ValueError):
                fallback_provider = ProviderName(raw.fallback_provider)

        cfg = ProgramSettings(
            openai_key=SecretStr(raw.openai_key.strip()),
            anthropic_key=SecretStr(raw.anthropic_key.strip()),
            gemini_key=SecretStr(raw.gemini_key.strip()),
            openai_model=raw.openai_model.strip(),
            anthropic_model=raw.anthropic_model.strip(),
            gemini_model=raw.gemini_model.strip(),
            objective=raw.objective.strip(),
            openai_system_prompt=raw.openai_system_prompt.strip(),
            anthropic_system_prompt=raw.anthropic_system_prompt.strip(),
            gemini_system_prompt=raw.gemini_system_prompt.strip(),
            starter_provider=starter,
            max_output_tokens=max(1, int(raw.max_output_tokens or 1200)),
            context_turns=max(1, int(raw.context_turns or 20)),
            stop_phrase=raw.stop_phrase,
            active_plugins=tuple(raw.active_plugins),
            active_memory_cells=tuple(raw.active_memory_cells),
            active_pack_id=raw.active_pack_id or None,
            enabled_providers=tuple(raw.enabled_providers),
            participant_order=tuple(raw.participant_order),
            routing_mode=raw.routing_mode,
            fallback_provider=fallback_provider,
            retry_failed_turn_once=bool(raw.retry_failed_turn_once),
            stream=bool(raw.stream),
            code_runner_enabled=bool(raw.code_runner_enabled),
            max_spend_usd=_safe_parse_spend(raw.max_spend_usd),
            openai_pcfg=ProviderConfig(
                temperature=round(raw.openai_temperature, 2),
                top_p=round(raw.openai_top_p, 2),
                temperature_enabled=bool(raw.openai_temperature_enabled),
                top_p_enabled=bool(raw.openai_top_p_enabled),
            ),
            anthropic_pcfg=ProviderConfig(
                temperature=round(raw.anthropic_temperature, 2),
                top_p=round(raw.anthropic_top_p, 2),
                temperature_enabled=bool(raw.anthropic_temperature_enabled),
                top_p_enabled=bool(raw.anthropic_top_p_enabled),
            ),
            gemini_pcfg=ProviderConfig(
                temperature=round(raw.gemini_temperature, 2),
                top_p=round(raw.gemini_top_p, 2),
                temperature_enabled=bool(raw.gemini_temperature_enabled),
                top_p_enabled=bool(raw.gemini_top_p_enabled),
            ),
            ollama_endpoint=raw.ollama_endpoint.strip() or "http://localhost:11434",
            ollama_model=raw.ollama_model.strip(),
            ollama_system_prompt=raw.ollama_system_prompt.strip(),
            ollama_pcfg=ProviderConfig(
                temperature=round(raw.ollama_temperature, 2),
                top_p=round(raw.ollama_top_p, 2),
                temperature_enabled=bool(raw.ollama_temperature_enabled),
                top_p_enabled=bool(raw.ollama_top_p_enabled),
            ),
        )
        self.config = cfg
        self.max_bridge_turns = max(1, int(raw.auto_turns or 6))
        with contextlib.suppress(ValueError):
            self.set_turn_policy(TurnPolicy(raw.turn_policy))
        return cfg

    # ── memory cell / pack helpers ───────────────────────────────────────

    def available_packs(self) -> list[CellPack]:
        """All registered cell packs, for display in the UI."""
        return list_cell_packs()

    def available_cells(self) -> list[MemoryCell]:
        """All registered cells, for detailed cell browser."""
        return list_memory_cells()

    def apply_pack(self, pack_id: str) -> None:
        """Set active_pack_id and sync active_memory_cells from the pack."""
        pack = get_cell_pack(pack_id)
        if pack is None:
            return
        self.config = replace(
            self.config,
            active_pack_id=pack_id,
            active_memory_cells=tuple(pack.cell_ids),
        )
        self.recompile_prompts()

    def recompile_prompts(self) -> None:
        """Rebuild compiled_prompts dict for all providers from current config."""
        for provider in ProviderName:
            sys_prompt = self.config.system_prompt_for(provider)
            compiled = compile_system_prompt(
                provider=provider,
                base_system_prompt=sys_prompt,
                objective=self.config.objective,
                selected_cell_ids=self.config.active_memory_cells,
            )
            self.compiled_prompts[provider.value] = compiled.system_prompt
            self.orchestrator.active_cell_ids = compiled.active_cell_ids

    def get_compiled_prompt(self, provider: ProviderName) -> str:
        """Return the compiled system prompt for a provider (empty if not compiled)."""
        if not self.compiled_prompts:
            self.recompile_prompts()
        return self.compiled_prompts.get(provider.value, "")

    def active_pack_name(self) -> str:
        """Display name of the currently active pack."""
        if not self.config.active_pack_id:
            return "Custom"
        pack = get_cell_pack(self.config.active_pack_id)
        return pack.name if pack else "Unknown"

    def orchestrator_config(self) -> OrchestratorConfig:
        """Build an OrchestratorConfig from current viewmodel state."""
        return OrchestratorConfig(
            turn_policy=self.orchestrator.turn_policy,
            starter_provider=self.config.starter_provider,
            max_turns=self.max_bridge_turns,
            active_cell_ids=list(self.config.active_memory_cells),
            active_pack_id=self.config.active_pack_id,
            stop_phrase=self.config.stop_phrase,
        )

    def set_turn_policy(self, policy: TurnPolicy) -> None:
        log.info("set_turn_policy: %s → %s  %s", self.orchestrator.turn_policy, policy, trace_fields())
        """Update the orchestrator's turn policy (called from UI binding)."""
        self.orchestrator.turn_policy = policy

    # ── session management ────────────────────────────────────────────────

    def set_sessions(self, sessions: list[SessionInfo]) -> None:
        self.sessions = list(sessions)
        if self.selected_session_index is not None and self.selected_session_index >= len(self.sessions):
            self.selected_session_index = None

    def select_session_index(self, index: int | None) -> SessionInfo | None:
        if index is None:
            self.selected_session_index = None
            return None
        if index < 0 or index >= len(self.sessions):
            raise IndexError(f"session index out of range: {index}")
        self.selected_session_index = index
        selected = self.sessions[index]
        self.selected_session_id = selected.id
        return selected

    def selected_session(self) -> SessionInfo | None:
        if self.selected_session_index is None:
            return None
        if self.selected_session_index >= len(self.sessions):
            return None
        return self.sessions[self.selected_session_index]

    def on_session_created(self, session: SessionInfo) -> None:
        log.info("on_session_created: %s  %s", session.id, trace_fields())
        self.selected_session_id = session.id
        self.total_tokens = 0
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.total_cost_usd = 0.0
        self.total_tts_input_tokens = 0
        self.total_tts_cost_usd = 0.0
        self.bridge_stop_providers.clear()
        self.status = f"New session: {session.name}"
        self.config = replace(self.config, objective=session.objective)
        if session.active_pack_id:
            self.apply_pack(session.active_pack_id)

    def on_session_loaded(self, session: SessionInfo, turns: list[Turn]) -> None:
        log.info("on_session_loaded: %s turns=%d  %s", session.id, len(turns), trace_fields())
        self.selected_session_id = session.id
        self.config = replace(self.config, objective=session.objective)
        fallback_tokens = sum(turn.token_count for turn in turns)
        self.total_tokens = session.total_tokens if session.total_tokens > 0 else fallback_tokens
        self.total_input_tokens = session.total_input_tokens
        self.total_output_tokens = session.total_output_tokens if session.total_output_tokens > 0 else fallback_tokens
        self.total_cost_usd = session.total_cost_usd
        self.total_tts_cost_usd = session.total_tts_cost_usd
        self.total_tts_input_tokens = session.total_tts_input_tokens
        self.bridge_stop_providers.clear()
        self.status = f"Loaded: {session.name}  ({len(turns)} turns)"
        if session.active_pack_id:
            self.apply_pack(session.active_pack_id)

    def on_transcript_cleared(self) -> None:
        self.total_tokens = 0
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.total_cost_usd = 0.0
        self.total_tts_input_tokens = 0
        self.total_tts_cost_usd = 0.0
        self.bridge_stop_providers.clear()
        self.status = "Transcript cleared."
        self.request_in_flight = False
        self.stop_requested = False
        self.auto_running = False
        self.auto_remaining = 0

    def start_auto_bridge(self, turns: int) -> None:
        self.auto_running = True
        self.auto_remaining = max(1, int(turns or 1))
        self.bridge_stop_providers.clear()

    def begin_request(self, provider: ProviderName) -> None:
        log.debug("begin_request: provider=%s  %s", provider.value, trace_fields())
        self.request_in_flight = True
        self.stop_requested = False
        self.last_provider = provider
        self.orchestrator.on_turn_start(provider)
        self.status = f"Requesting {provider.value}…"

    def on_stop_requested(self) -> None:
        self.auto_running = False
        self.auto_remaining = 0
        self.stop_requested = True
        self.status = "Stopped."

    def on_error(self, provider: ProviderName, error: str) -> None:
        self.request_in_flight = False
        self.auto_running = False
        self.auto_remaining = 0
        self.stop_requested = False
        self.status = f"{provider.value} error: {error}"

    def mark_idle(self) -> None:
        log.debug("mark_idle  %s", trace_fields())
        self.request_in_flight = False
        self.stop_requested = False
        if self.status.startswith("Requesting "):
            self.status = "Idle"

    def on_provider_success(
        self,
        provider: ProviderName,
        text: str,
        token_count: int,
        stop_phrase: str,
        participants: list[ProviderName] | None = None,
    ) -> AutoBridgeDecision:
        self.request_in_flight = False
        self.stop_requested = False
        self.last_provider = provider
        self.total_tokens += token_count
        self.status = f"✓ {provider.value} — {token_count} tokens"

        normalized_stop = stop_phrase.strip()
        stop_detected = bool(normalized_stop and normalized_stop in text)

        if stop_detected:
            if not participants:
                self.auto_running = False
                self.auto_remaining = 0
                self.status = f"Stop phrase from {provider.value}. Auto halted."
                return AutoBridgeDecision(continue_auto=False, halted=True, reason="stop_phrase")
            self.bridge_stop_providers.add(provider.value)

        required_participants = {p.value for p in (participants or [])}
        if required_participants and self.bridge_stop_providers >= required_participants:
            self.auto_running = False
            self.auto_remaining = 0
            self.status = "Consensus reached. Auto halted."
            return AutoBridgeDecision(continue_auto=False, halted=True, reason="consensus_stop")

        if self.auto_running and self.auto_remaining > 1:
            self.auto_remaining -= 1
            next_provider = self._next_provider(provider, participants or [ProviderName.OPENAI, ProviderName.ANTHROPIC])
            return AutoBridgeDecision(
                continue_auto=True,
                halted=False,
                next_provider=next_provider,
            )

        self.auto_running = False
        self.auto_remaining = 0
        return AutoBridgeDecision(continue_auto=False, halted=False)

    def _next_provider(self, current: ProviderName, participants: list[ProviderName]) -> ProviderName:
        if not participants:
            return current
        if current not in participants:
            return participants[0]
        idx = participants.index(current)
        return participants[(idx + 1) % len(participants)]
