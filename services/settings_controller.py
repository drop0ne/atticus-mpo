"""
services/settings_controller.py
────────────────────────────────
Concrete controller for ProgramSettings lifecycle.

Responsibilities:
- Load ProgramSettings from persistence
- Validate / normalize ProgramSettings
- Save ProgramSettings to persistence
- Create draft copies for dialog editing
- Push settings into UI variables
- Pull edited settings from UI variables
- Dirty-state tracking

Sprint: B5 — Settings / State / Catalog Consolidation
"""
from __future__ import annotations

import math
from dataclasses import replace
from typing import TYPE_CHECKING

from core.errors import ConfigError
from core.logging_config import get_logger
from core.trace_context import trace_fields
from core.types import (
    ProgramSettings,
    ProviderConfig,
    ProviderName,
    SecretStr,
    parse_optional_nonnegative_float,
)
from persistence.config_store import (
    load_config,
    save_config,
)
from services.bridge_run import validate_auto_turn_limit
from services.manual_turn import eligible_bridge_providers
from services.orchestrator import TurnPolicy

if TYPE_CHECKING:
    from pathlib import Path

log = get_logger("settings_controller")


class SettingsController:
    """Concrete controller — no abstract base, no registry."""

    def __init__(self) -> None:
        self._settings: ProgramSettings = ProgramSettings()
        self._dirty: bool = False

    # ── Load / Save ──────────────────────────────────────────────────

    def load(self) -> ProgramSettings:
        """Load settings from persistence and set as authoritative."""
        self._settings = load_config()
        self._dirty = False
        log.info("Settings loaded from persistence  %s", trace_fields())
        return self._settings

    def save(self) -> Path:
        """Persist the current authoritative settings."""
        path = save_config(self._settings)
        self._dirty = False
        log.info("Settings saved to %s  %s", path, trace_fields())
        return path

    # ── Authoritative access ─────────────────────────────────────────

    @property
    def settings(self) -> ProgramSettings:
        return self._settings

    @property
    def dirty(self) -> bool:
        return self._dirty

    def update(self, new_settings: ProgramSettings) -> None:
        """Replace authoritative settings and mark dirty."""
        self._settings = new_settings
        self._dirty = True

    # ── Draft pattern ────────────────────────────────────────────────

    def create_draft(self) -> ProgramSettings:
        """Create a deep-copy draft for dialog editing.

        The draft is a fully independent ProgramSettings instance.
        Edits to the draft do NOT affect the authoritative settings.
        """
        # ProgramSettings is frozen, but SecretStr contains mutable _value.
        # Since ProgramSettings fields are all immutable primitives, tuples,
        # and frozen dataclasses, we can use replace() for a safe copy.
        # SecretStr is immutable in practice (no setter).
        return replace(self._settings)

    def commit_draft(self, draft: ProgramSettings) -> None:
        """Commit a dialog draft as the new authoritative settings.

        Validates and normalizes before accepting.
        """
        normalized = self.normalize(draft)
        self._settings = normalized
        self._dirty = True
        log.info("Draft committed as authoritative settings  %s", trace_fields())

    def apply_native_draft(self, draft: ProgramSettings) -> None:
        """Accept a Qt draft for this application run without writing either store."""
        self.update(self._validated_native_draft(draft))

    def save_native_draft(self, draft: ProgramSettings) -> Path:
        """Persist the candidate before promoting it to the accepted run settings."""
        candidate = self._validated_native_draft(draft)
        try:
            path = save_config(candidate, require_all=True)
        except OSError as exc:
            raise ConfigError(
                "Could not write the settings file. Previously applied settings remain active. "
                "The OS keyring may already contain credential changes."
            ) from exc
        self._settings = candidate
        self._dirty = False
        return path

    def _validated_native_draft(self, draft: ProgramSettings) -> ProgramSettings:
        """Validate editable native controls, including intentional zero participants."""
        validate_auto_turn_limit(draft.max_bridge_turns)
        if not set(draft.participant_order).issubset({p.value for p in ProviderName}):
            raise ValueError("Choose known providers for the Bridge Auto order.")
        if len(set(draft.participant_order)) != len(draft.participant_order):
            raise ValueError("List each provider only once in the Bridge Auto order.")
        if draft.stop_phrase and draft.stop_phrase.splitlines() != [draft.stop_phrase]:
            raise ValueError("Use a single line for the Auto stop phrase.")
        if draft.max_output_tokens < 1 or draft.context_turns < 1:
            raise ValueError("Output token and context turn limits must be positive.")
        if draft.max_spend_usd is not None and (
            not math.isfinite(draft.max_spend_usd) or draft.max_spend_usd < 0
        ):
            raise ValueError("Enter a finite, nonnegative spend limit or leave it empty.")
        if not math.isfinite(draft.ollama_timeout_seconds) or draft.ollama_timeout_seconds <= 0:
            raise ValueError("The Ollama timeout must be a positive duration.")
        if draft.turn_policy not in {policy.value for policy in TurnPolicy}:
            raise ValueError("Select a supported turn policy.")
        if not set(draft.enabled_providers).issubset({p.value for p in ProviderName}):
            raise ValueError("Select only supported providers.")
        # Empty secret editors mean keep the accepted value, including on repeated Apply.
        candidate = replace(
            draft,
            openai_key=draft.openai_key or self.settings.openai_key,
            anthropic_key=draft.anthropic_key or self.settings.anthropic_key,
            gemini_key=draft.gemini_key or self.settings.gemini_key,
        )
        if (candidate.starter_provider != self.settings.starter_provider
                and candidate.starter_provider not in eligible_bridge_providers(candidate)):
            raise ValueError("Enable the selected starter and configure its model and connection.")
        return candidate

    # ── Validation / normalization ───────────────────────────────────

    @staticmethod
    def normalize(settings: ProgramSettings) -> ProgramSettings:
        """Normalize and clamp settings to valid ranges."""
        max_tokens = max(1, settings.max_output_tokens)
        context_turns = max(1, settings.context_turns)

        # Ensure enabled_providers is a tuple of valid provider names
        valid_providers = {p.value for p in ProviderName}
        enabled = tuple(p for p in settings.enabled_providers if p in valid_providers)
        if not enabled:
            enabled = (ProviderName.OPENAI.value,)

        participant_order = tuple(
            p for p in settings.participant_order if p in valid_providers
        )
        if not participant_order:
            participant_order = enabled

        return replace(
            settings,
            max_output_tokens=max_tokens,
            context_turns=context_turns,
            enabled_providers=enabled,
            participant_order=participant_order,
        )

    # ── Conversion helpers ───────────────────────────────────────────

    @staticmethod
    def build_from_ui_values(
        *,
        openai_key: str,
        anthropic_key: str,
        gemini_key: str,
        openai_model: str,
        anthropic_model: str,
        gemini_model: str,
        objective: str,
        openai_system_prompt: str,
        anthropic_system_prompt: str,
        gemini_system_prompt: str,
        ollama_endpoint: str,
        ollama_model: str,
        ollama_system_prompt: str,
        starter_provider: str,
        max_output_tokens: int,
        context_turns: int,
        stop_phrase: str,
        stream: bool,
        code_runner_enabled: bool,
        active_plugins: tuple[str, ...],
        active_memory_cells: tuple[str, ...],
        active_pack_id: str | None,
        enabled_providers: tuple[str, ...],
        participant_order: tuple[str, ...],
        turn_policy: str,
        routing_mode: str,
        fallback_provider_raw: str,
        retry_failed_turn_once: bool,
        max_spend_usd_raw: str,
        openai_heat_level: str,
        anthropic_heat_level: str,
        gemini_heat_level: str,
        ollama_heat_level: str,
        openai_topp_level: str,
        anthropic_topp_level: str,
        gemini_topp_level: str,
        ollama_topp_level: str,
    ) -> ProgramSettings:
        """Build ProgramSettings from UI field values.

        This replaces the _read_view_input → build_config scrape pipeline.
        """
        from services.sampling_resolver import resolve_sampling

        try:
            starter = ProviderName(starter_provider)
        except ValueError:
            starter = ProviderName.OPENAI

        fallback: ProviderName | None = None
        if fallback_provider_raw and fallback_provider_raw != "disabled":
            try:
                fallback = ProviderName(fallback_provider_raw)
            except ValueError:
                fallback = None

        try:
            max_spend = parse_optional_nonnegative_float(max_spend_usd_raw)
        except (TypeError, ValueError):
            max_spend = None

        # Build ProviderConfig for each provider using symbolic levels
        def _pcfg(heat: str, topp: str) -> ProviderConfig:
            resolved = resolve_sampling(
                provider_id="config",
                model_id="",
                heat_level=heat,
                top_p_level=topp,
            )
            temp = resolved.temperature if resolved.temperature is not None else 0.5
            top_p_val = resolved.top_p if resolved.top_p is not None else 1.0
            return ProviderConfig(
                temperature=round(temp, 2),
                top_p=round(top_p_val, 2),
                temperature_enabled=True,
                top_p_enabled=(topp != "default_off"),
                heat_level=resolved.heat_level.value,
                top_p_level=resolved.top_p_level.value,
            )

        return ProgramSettings(
            openai_key=SecretStr(openai_key.strip()),
            anthropic_key=SecretStr(anthropic_key.strip()),
            gemini_key=SecretStr(gemini_key.strip()),
            openai_model=openai_model.strip(),
            anthropic_model=anthropic_model.strip(),
            gemini_model=gemini_model.strip(),
            objective=objective.strip(),
            openai_system_prompt=openai_system_prompt.strip(),
            anthropic_system_prompt=anthropic_system_prompt.strip(),
            gemini_system_prompt=gemini_system_prompt.strip(),
            starter_provider=starter,
            max_output_tokens=max(1, max_output_tokens),
            context_turns=max(1, context_turns),
            stop_phrase=stop_phrase,
            stream=stream,
            code_runner_enabled=code_runner_enabled,
            active_plugins=active_plugins,
            active_memory_cells=active_memory_cells,
            active_pack_id=active_pack_id or None,
            enabled_providers=enabled_providers,
            participant_order=participant_order,
            turn_policy=turn_policy,
            routing_mode=routing_mode,
            fallback_provider=fallback,
            retry_failed_turn_once=retry_failed_turn_once,
            max_spend_usd=max_spend,
            ollama_endpoint=ollama_endpoint.strip() or "http://localhost:11434",
            ollama_model=ollama_model.strip(),
            ollama_system_prompt=ollama_system_prompt.strip(),
            openai_pcfg=_pcfg(openai_heat_level, openai_topp_level),
            anthropic_pcfg=_pcfg(anthropic_heat_level, anthropic_topp_level),
            gemini_pcfg=_pcfg(gemini_heat_level, gemini_topp_level),
            ollama_pcfg=_pcfg(ollama_heat_level, ollama_topp_level),
        )
