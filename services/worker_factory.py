"""
services/worker_factory.py
───────────────────────────
Factory for spawning headless child WorkerSession instances.

v5.0.0-alpha.4: Creates child sessions in the database with
parent_session_id, applies WorkerConfigOverride, instantiates
a headless WorkerSession, registers it with WorkerRegistry,
and starts it via WorkerSession.start().

The factory does NOT create UI windows.  If a UI needs to observe
a child worker, it may do so through the existing event-queue
polling pattern (WorkerSession.drain_events).

This class does NOT import Tkinter.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable

from core.logging_config import get_logger
from core.profiles import MissionProfile
from core.session import WorkerSession
from core.trace_context import trace_fields
from core.types import (
    ProgramSettings,
    ProviderName,
    WorkerConfigOverride,
)
from core.work_chunk import WorkChunk
from persistence.sqlite_store import SqliteStore
from services.cost_service import estimate_turn_cost
from services.session_turn_adapter import ProviderTurnAdapter
from services.worker_registry import WorkerRegistry

log = get_logger("worker_factory")


class WorkerFactory:
    """Spawns and manages headless child WorkerSession instances.

    Usage:
        factory = WorkerFactory(store, registry, config_getter)
        child_sid = factory.spawn_worker(
            parent_session_id="parent-abc",
            objective="Research topic X",
            override=WorkerConfigOverride(model_id="gpt-5.4-mini"),
        )
    """

    def __init__(
        self,
        store: SqliteStore,
        registry: WorkerRegistry,
        config_getter: Callable[[], ProgramSettings],
    ) -> None:
        self._store = store
        self._registry = registry
        self._config_getter = config_getter

    def spawn_worker(
        self,
        parent_session_id: str,
        objective: str,
        override: WorkerConfigOverride | None = None,
    ) -> str:
        """Spawn a headless child worker linked to a parent session.

        Returns the new child session_id.
        """
        override = override or WorkerConfigOverride()
        cfg = self._config_getter()

        # Resolve effective config from override + parent config
        provider_str = override.provider or cfg.starter_provider.value
        try:
            provider_name = ProviderName(provider_str)
        except ValueError:
            provider_name = cfg.starter_provider

        model_id = override.model_id or cfg.model_for(provider_name)
        system_prompt = override.system_prompt or cfg.system_prompt_for(provider_name)
        temperature = override.temperature  # None = use provider default
        max_spend = override.max_spend_usd or cfg.max_spend_usd

        # Create child session in DB with parent linkage
        child_sid = self._store.new_session(
            name=f"worker-{uuid.uuid4().hex[:8]}",
            objective=objective,
            parent_session_id=parent_session_id,
        )

        log.info(
            "Spawning child worker: child=%s parent=%s provider=%s model=%s budget=%s  %s",
            child_sid, parent_session_id, provider_name.value, model_id, max_spend,
            trace_fields(),
        )

        # Build execution profile
        profile = MissionProfile(
            profile_id=f"child-{child_sid[:8]}",
            goal=objective,
            provider=provider_name.value,
            model=model_id,
            system_prompt=system_prompt,
            operator_seed_instructions="",
            autonomous=True,
            multi_turn=True,
            max_auto_turns=25,
            provider_rotation=(provider_name.value,),
            max_spend_usd=max_spend,
        )

        # Build executor factory for the child
        pcfg = cfg.pcfg_for(provider_name)
        if temperature is not None:
            from dataclasses import replace
            pcfg = replace(pcfg, temperature=temperature)

        def _make_executor(prov_str: str) -> ProviderTurnAdapter:
            try:
                prov = ProviderName(prov_str)
            except ValueError:
                prov = provider_name
            return ProviderTurnAdapter(
                provider_name=prov,
                api_key=cfg.key_for(prov),
                model_id=cfg.model_for(prov),
                provider_config=pcfg,
                max_output_tokens=cfg.max_output_tokens,
                context_turns=cfg.context_turns,
                stream=cfg.stream,
                cell_ids=tuple(cfg.active_memory_cells),
                ollama_timeout_seconds=cfg.ollama_timeout_seconds,
            )

        # Build work chunk
        chunk = WorkChunk(
            chunk_id=f"child-chunk-{child_sid[:8]}",
            parent_job_id=parent_session_id,
            title=f"Worker: {objective[:60]}",
            objective=objective,
            context="",
        )

        # Create headless WorkerSession with budget enforcement
        session = WorkerSession(
            chunk=chunk,
            profile=profile,
            executor_factory=_make_executor,
            cost_estimator=estimate_turn_cost,
        )

        # Register and start
        self._registry.register(session)
        session.start()

        log.info(
            "Child worker started: child=%s session_id=%s  %s",
            child_sid, session.session_id, trace_fields(),
        )
        return child_sid
