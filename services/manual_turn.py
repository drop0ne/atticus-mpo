"""Frozen provider and mission snapshots shared by the desktop front ends."""

from __future__ import annotations

from uuid import uuid4

from core.profiles import MissionProfile
from core.types import ProgramSettings, ProviderName, Turn
from core.work_chunk import WorkChunk
from services.provider_history import eligible_history
from services.session_turn_adapter import ProviderTurnAdapter


def eligible_bridge_providers(config: ProgramSettings) -> list[ProviderName]:
    """Return configured participants in the stable Bridge Step rotation order."""
    return [
        provider for provider in ProviderName
        if provider.value in config.enabled_providers
        and config.model_for(provider).strip()
        and config.key_for(provider).get_secret().strip()
    ]


def build_turn_adapter(
    provider: ProviderName, cfg: ProgramSettings, seed_turns: tuple[Turn, ...], *, model_override: str | None = None,
) -> ProviderTurnAdapter:
    # A detached worker's explicit wire model supersedes the configured model profile.
    model = cfg.model_for(provider) if model_override is None else model_override
    return ProviderTurnAdapter(
        provider_name=provider,
        api_key=cfg.key_for(provider),
        model_id=model,
        provider_config=cfg.pcfg_for(provider),
        max_output_tokens=cfg.max_output_tokens,
        context_turns=cfg.context_turns,
        stream=cfg.stream,
        cell_ids=cfg.active_memory_cells,
        ollama_timeout_seconds=cfg.ollama_timeout_seconds,
        seed_turns=eligible_history(seed_turns),
        system_prompt=cfg.system_prompt_for(provider),
        profile_ids=cfg.provider_profiles if model_override is None else (),
    )


def manual_turn_mission(
    provider: ProviderName, cfg: ProgramSettings,
) -> tuple[WorkChunk, MissionProfile]:
    chunk = WorkChunk(
        chunk_id=uuid4().hex[:12],
        parent_job_id="manual-send",
        title=f"Send: {provider.value}",
        objective=cfg.objective,
        context="",
    )
    profile = MissionProfile(
        profile_id=uuid4().hex[:12],
        goal=cfg.objective,
        provider=provider.value,
        model=cfg.model_for(provider),
        system_prompt=cfg.system_prompt_for(provider),
        operator_seed_instructions="",
        settings={
            "max_output_tokens": cfg.max_output_tokens,
            "context_turns": cfg.context_turns,
            "stream": cfg.stream,
        },
    )
    return chunk, profile
