"""Validate and freeze a detached operator worker before acquiring execution ownership."""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from core.profiles import MissionProfile
from core.session import WorkerSession as HeadlessSession
from core.types import ProgramSettings, ProviderName, SessionInfo, Turn
from core.work_chunk import WorkChunk
from core.worker_delivery import WorkerIdentity
from providers.base import MAX_CONTEXT_TURNS
from services.bridge_run import (
    MAX_AUTO_TURNS,
    validate_provider_connection,
    validate_provider_price,
    validate_session_budget,
)
from services.manual_turn import build_turn_adapter, manual_turn_mission
from services.provider_history import eligible_history
from services.session_turn_adapter import ProviderTurnAdapter
from services.worker_run import OperatorSession as WorkerSession


@dataclass(frozen=True, slots=True)
class WorkerPlan:
    parent_id: str
    parent_name: str
    provider: ProviderName
    model_id: str
    requested_model_id: str
    objective: str
    turn_limit: int
    max_spend_usd: float | None
    _chunk: WorkChunk = field(repr=False)
    _profile: MissionProfile = field(repr=False)
    _adapter: ProviderTurnAdapter = field(repr=False)
    _seed: tuple[Turn, ...] = field(repr=False)

    def bind(self, worker: HeadlessSession) -> WorkerIdentity:
        worker.validate_interactive_owner(self._chunk, self._profile, self._adapter)
        if (self._chunk.parent_job_id != self.parent_id or self._chunk.objective != self.objective
                or self._profile.goal != self.objective or self._profile.provider != self.provider.value
                or self._profile.model != self.model_id or self._adapter.dispatch_model_id != self.model_id
                or self._profile.max_auto_turns != self.turn_limit or self._profile.max_spend_usd != self.max_spend_usd
                or self._seed != worker.seed_turns):
            raise ValueError("Worker identity differs from the frozen plan.")
        return WorkerIdentity(self.parent_id, worker.session_id, self._chunk.chunk_id,
                              self.provider.value, self.model_id, self.objective)

    def build_worker(self) -> WorkerSession:
        """Construct an idle worker. Its owner registers the run before calling start."""
        return WorkerSession(self._chunk, self._profile, interactive_executor=self._adapter,
                             seed_turns=tuple(replace(turn) for turn in self._seed))


def plan_worker(
    config: ProgramSettings, parent: SessionInfo | None, history: tuple[Turn, ...], objective: str,
    *, provider: ProviderName | str | None = None, model_id: str | None = None,
    include_parent_history: bool = False, turn_limit: int | None = None, has_unpriced_turns: bool = False,
) -> WorkerPlan:
    if parent is None or not parent.id:
        raise ValueError("Select an existing parent session before launching a worker.")
    objective = objective.strip()
    if not objective:
        raise ValueError("Enter a worker objective.")
    try:
        selected = ProviderName(config.starter_provider if provider is None else provider)
    except ValueError as exc:
        raise ValueError("Choose a supported worker provider.") from exc
    if selected not in config.enabled_providers:
        raise ValueError(f"Enable {selected.value} before using it for this worker.")
    override = model_id.strip() if model_id is not None else None
    requested = config.model_for(selected) if override is None else override
    validate_provider_connection(selected, config, requested)

    limit = config.max_bridge_turns if turn_limit is None else turn_limit
    if type(limit) is not int or not 1 <= limit <= MAX_AUTO_TURNS:
        raise ValueError(f"Set the worker turn limit to an integer from 1 to {MAX_AUTO_TURNS}.")
    if config.max_output_tokens < 1 or config.context_turns < 1:
        raise ValueError("Set positive output and context limits.")
    seed: tuple[Turn, ...] = ()
    if include_parent_history:
        history = eligible_history(history)
        if any(turn.session_id not in (None, parent.id) for turn in history):
            raise ValueError("Selected history belongs to a different parent.")
        seed = tuple(replace(turn) for turn in history[-config.context_turns:])
        # Each resume adds one finalized response and one operator instruction.
        if len(seed) + 2 * (limit - 1) > MAX_CONTEXT_TURNS:
            raise ValueError("The parent context and planned worker turns exceed the provider history limit.")

    adapter = build_turn_adapter(selected, config, (), model_override=override)
    if not adapter.dispatch_model_id.strip():
        raise ValueError("Select a valid runtime model for the worker.")
    if config.max_spend_usd is not None:
        validate_session_budget(parent, config.max_spend_usd, has_unpriced_turns and selected != ProviderName.OLLAMA)
        validate_provider_price(selected, adapter.dispatch_model_id)

    chunk, profile = manual_turn_mission(selected, config)
    chunk = replace(chunk, parent_job_id=parent.id, title=f"Worker: {selected.value}", objective=objective)
    profile = replace(profile, goal=objective, model=adapter.dispatch_model_id, multi_turn=True,
                      max_auto_turns=limit, max_spend_usd=config.max_spend_usd)
    return WorkerPlan(parent.id, parent.name, selected, adapter.dispatch_model_id, requested,
                      objective, limit, config.max_spend_usd, chunk, profile, adapter, seed)
