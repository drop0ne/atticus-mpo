"""
services/agent_coordinator.py
──────────────────────────────
Parent/child lifecycle coordinator for ATTICUS v5.0.0-beta.1.

Wires the control-signal parser, WorkerFactory, WorkerRegistry,
DistillationService, and WorkerSession turn interceptor into a
coherent spawn → pause → distill → resume lifecycle.

Execution model:
- The coordinator provides a `turn_interceptor` callback that is
  injected into the parent WorkerSession at construction time.
- When the parent emits a turn containing a valid spawn signal,
  the interceptor returns True, causing the parent to pause.
- A separate daemon monitor thread watches the child for completion.
- On child completion, the monitor distills the transcript, saves
  the StoredMemoryCell, updates the parent's usage, and resumes
  the parent via send_instruction().
- NO time.sleep() or thread.join() in the parent worker thread.
- NO Tkinter imports.

Usage:
    coordinator = AgentCoordinator(
        store=store, factory=factory, registry=registry,
        config_getter=config_getter,
    )
    # Get the interceptor to inject into parent WorkerSession
    interceptor = coordinator.make_turn_interceptor(parent_session)
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable

from core.logging_config import get_logger
from core.session import SessionState, WorkerSession
from core.trace_context import trace_fields
from core.types import ProgramSettings, WorkerConfigOverride
from persistence.sqlite_store import SqliteStore
from services.context_injection import fetch_and_format_context
from services.distillation_service import DistillationService
from services.session_turn_adapter import ProviderTurnAdapter
from services.signal_parser import parse_spawn_signal
from services.worker_factory import WorkerFactory
from services.worker_registry import WorkerRegistry

log = get_logger("agent_coordinator")

_CHILD_POLL_INTERVAL = 0.1  # seconds between child state checks


class AgentCoordinator:
    """Coordinates parent/child lifecycle for multi-agent spawning.

    Provides a turn_interceptor callback for the parent WorkerSession
    that detects spawn signals, spawns children, monitors completion,
    distills results, and resumes the parent — all without blocking
    the parent's daemon thread.
    """

    def __init__(
        self,
        *,
        store: SqliteStore,
        factory: WorkerFactory,
        registry: WorkerRegistry,
        config_getter: Callable[[], ProgramSettings],
    ) -> None:
        self._store = store
        self._factory = factory
        self._registry = registry
        self._config_getter = config_getter
        self._distillation = DistillationService(store)

    def make_turn_interceptor(
        self,
        parent_session: WorkerSession,
        parent_db_session_id: str,
    ) -> Callable[[str], bool]:
        """Create a turn interceptor callback for a parent WorkerSession.

        The returned callable is passed as turn_interceptor= to
        WorkerSession.__init__().  It parses each turn's text for
        spawn signals and handles the full lifecycle.
        """

        def _interceptor(turn_text: str) -> bool:
            signal = parse_spawn_signal(turn_text)
            if signal is None:
                return False  # normal text, no pause

            log.info(
                "Spawn signal detected in parent %s: objective=%r  %s",
                parent_session.session_id, signal.objective[:60], trace_fields(),
            )

            # Build override from signal
            override = WorkerConfigOverride(
                system_prompt=None,
                model_id=signal.model_id,
                provider=signal.provider,
                temperature=signal.temperature,
                max_spend_usd=signal.max_spend_usd,
            )

            # Spawn child via factory (creates DB session + starts worker)
            child_db_sid = self._factory.spawn_worker(
                parent_session_id=parent_db_session_id,
                objective=signal.objective,
                override=override,
            )

            # Launch a daemon monitor thread to watch the child
            # The parent will pause (interceptor returns True) and
            # the monitor will resume it when the child completes.
            monitor = threading.Thread(
                target=self._monitor_child,
                args=(parent_session, parent_db_session_id, child_db_sid),
                name=f"child-monitor-{child_db_sid[:8]}",
                daemon=True,
            )
            monitor.start()

            return True  # request parent pause

        return _interceptor

    def _monitor_child(
        self,
        parent_session: WorkerSession,
        parent_db_session_id: str,
        child_db_session_id: str,
    ) -> None:
        """Monitor a child worker and handle post-completion lifecycle.

        Runs on a daemon thread.  Polls the child's state via
        WorkerRegistry until it reaches a terminal state, then
        distills, saves the cell, updates parent cost, and resumes
        the parent.
        """
        log.info(
            "Monitoring child %s for parent %s  %s",
            child_db_session_id, parent_db_session_id, trace_fields(),
        )

        # Find the child WorkerSession in the registry
        # The factory registered it, but it's keyed by WorkerSession.session_id
        # (the internal hex ID), not the DB session ID.  We need to find it.
        child_session: WorkerSession | None = None
        for worker in self._registry.all_workers():
            # The child was just spawned — check if it's the most recent
            # registration.  In practice, the factory creates one worker
            # per spawn_worker call, so this is safe.
            child_session = worker
        if child_session is None:
            log.warning("Child worker not found in registry — resuming parent")
            parent_session.send_instruction("[child worker not found — resuming]")
            return

        # Poll until child reaches terminal state (no sleep in parent thread!)
        _TERMINAL = frozenset({
            SessionState.COMPLETED,
            SessionState.CANCELLED,
            SessionState.DISCARDED,
            SessionState.FAILED,
        })
        while child_session.state not in _TERMINAL:
            time.sleep(_CHILD_POLL_INTERVAL)

        child_result = child_session.get_result()
        child_transcript = child_result.transcript if child_result else ()

        log.info(
            "Child %s completed (state=%s, %d transcript lines)  %s",
            child_db_session_id, child_session.state.value,
            len(child_transcript), trace_fields(),
        )

        # Distill child transcript → StoredMemoryCell for parent
        if child_session.state == SessionState.COMPLETED and child_transcript:
            executor = self._make_distillation_executor()
            distill_result = self._distillation.distill(
                executor=executor,
                parent_session_id=parent_db_session_id,
                child_session_id=child_db_session_id,
                transcript_lines=child_transcript,
            )

            # Attribute distillation cost to PARENT session
            if distill_result.cost_usd > 0:
                self._update_parent_cost(
                    parent_db_session_id,
                    distill_result.input_tokens,
                    distill_result.output_tokens,
                    distill_result.cost_usd,
                )

            resume_msg = (
                f"[child worker {child_db_session_id[:8]} completed — "
                f"findings distilled and injected]"
            )
            # Fetch all accumulated memory cells for parent context.
            # Pass query/task hints when available, but preserve backward
            # compatibility if the session record cannot be loaded.
            parent_info = self._store.get_session(parent_db_session_id)
            if parent_info is not None:
                cell_context = fetch_and_format_context(
                    self._store,
                    parent_db_session_id,
                    objective=parent_info.objective,
                    active_pack_id=parent_info.active_pack_id,
                    preferred_scope="project",
                )
            else:
                cell_context = fetch_and_format_context(self._store, parent_db_session_id)
            if cell_context:
                resume_msg = f"{resume_msg}\n{cell_context}"
        else:
            resume_msg = (
                f"[child worker {child_db_session_id[:8]} "
                f"ended with state={child_session.state.value}]"
            )

        # Deregister child from registry
        self._registry.deregister(child_session.session_id)

        # Resume parent
        parent_session.send_instruction(resume_msg)
        log.info(
            "Resumed parent %s after child %s  %s",
            parent_db_session_id, child_db_session_id, trace_fields(),
        )

    def _make_distillation_executor(self) -> ProviderTurnAdapter:
        """Create a ProviderTurnAdapter for the distillation LLM call."""
        cfg = self._config_getter()
        # Use the starter provider for distillation
        provider = cfg.starter_provider
        return ProviderTurnAdapter(
            provider_name=provider,
            api_key=cfg.key_for(provider),
            model_id=cfg.model_for(provider),
            provider_config=cfg.pcfg_for(provider),
            max_output_tokens=cfg.max_output_tokens,
            context_turns=cfg.context_turns,
            stream=False,  # no streaming for distillation
            cell_ids=tuple(cfg.active_memory_cells),
            ollama_timeout_seconds=cfg.ollama_timeout_seconds,
        )

    def _update_parent_cost(
        self,
        parent_session_id: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
    ) -> None:
        """Add distillation cost to the parent session's usage."""
        current = self._store.get_session(parent_session_id)
        if current is None:
            log.warning("Parent session %s not found for cost update", parent_session_id)
            return
        self._store.update_session_usage(
            parent_session_id,
            total_tokens=current.total_tokens + input_tokens + output_tokens,
            total_input_tokens=current.total_input_tokens + input_tokens,
            total_output_tokens=current.total_output_tokens + output_tokens,
            total_cost_usd=current.total_cost_usd + cost_usd,
            total_tts_cost_usd=current.total_tts_cost_usd,
            total_tts_input_tokens=current.total_tts_input_tokens,
        )
        log.info(
            "Distillation cost attributed to parent %s: +$%.6f  %s",
            parent_session_id, cost_usd, trace_fields(),
        )
