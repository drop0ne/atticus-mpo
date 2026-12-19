"""Preflight and construct one bounded native Bridge Auto mission."""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from core.measurements import valid_cost
from core.profiles import MissionProfile
from core.session import WorkerSession
from core.types import ProgramSettings, ProviderName, SessionInfo, Turn
from core.work_chunk import WorkChunk
from providers.base import MAX_CONTEXT_TURNS
from services.command_dispatch import is_command
from services.cost_service import estimate_turn_cost
from services.manual_turn import build_turn_adapter, manual_turn_mission
from services.orchestrator import TurnPolicy
from services.provider_history import eligible_history
from services.session_turn_adapter import ProviderTurnAdapter

if TYPE_CHECKING:
    from persistence.sqlite_store import AutoTurnReceipt, SqliteStore

MAX_AUTO_TURNS = 50
_UNVERIFIED_SPEND = (
    "Cannot evaluate this session's spend limit. Usage records are missing, inconsistent or unavailable."
)


def validate_auto_turn_limit(value: int) -> None:
    if type(value) is not int or not 1 <= value <= MAX_AUTO_TURNS:
        raise ValueError(f"Set the Bridge Auto turn limit to an integer from 1 to {MAX_AUTO_TURNS}.")


def validate_provider_connection(provider: ProviderName, config: ProgramSettings, model: str) -> None:
    if not model.strip():
        raise ValueError(f"Select a model for {provider.value} in Settings.")
    if not config.key_for(provider).get_secret().strip():
        raise ValueError(f"Configure the {provider.value} connection in Settings.")
    if provider == ProviderName.OLLAMA:
        try:
            endpoint = urlsplit(config.ollama_endpoint)
            if (endpoint.scheme not in {"http", "https"} or not endpoint.hostname
                    or endpoint.port == 0 or any(c.isspace() for c in endpoint.netloc)):
                raise ValueError
        except ValueError as exc:
            raise ValueError("Set a valid HTTP or HTTPS Ollama endpoint in Settings.") from exc
        if not math.isfinite(config.ollama_timeout_seconds) or config.ollama_timeout_seconds <= 0:
            raise ValueError("Set a positive finite Ollama timeout in Settings.")


def ordered_bridge_participants(config: ProgramSettings) -> tuple[ProviderName, ...]:
    """Validate every enabled participant and rotate the configured order to its starter."""
    enabled = set(config.enabled_providers)
    if not enabled:
        raise ValueError("Enable a provider in Settings to run Bridge Auto.")
    if enabled.difference(ProviderName):
        raise ValueError("An enabled Bridge Auto provider is unsupported.")
    if config.starter_provider not in enabled:
        raise ValueError("Choose an enabled Bridge starter in Settings.")
    for provider in ProviderName:
        if provider in enabled:
            validate_provider_connection(provider, config, config.model_for(provider))

    names = dict.fromkeys((*config.participant_order, *ProviderName))
    sequence = tuple(ProviderName(name) for name in names if name in enabled)
    first = sequence.index(config.starter_provider)
    return sequence[first:] + sequence[:first]


def auto_turn_cost(
    provider: ProviderName, model: str, input_tokens: int | None, output_tokens: int | None,
) -> float | None:
    """Return estimated provider billing or None if price or actual usage is unknown."""
    if provider == ProviderName.OLLAMA:
        return 0.0
    if input_tokens is None or output_tokens is None or min(input_tokens, output_tokens) < 0:
        return None
    if estimate_turn_cost(provider.value, model, 1, 1) <= 0.0:
        return None
    return estimate_turn_cost(provider.value, model, input_tokens, output_tokens)


def validate_session_budget(session: SessionInfo, limit: float, has_unpriced_turns: bool) -> None:
    if has_unpriced_turns:
        raise ValueError(_UNVERIFIED_SPEND)
    if not valid_cost(limit) or not valid_cost(session.total_cost_usd):
        raise ValueError("Cannot evaluate this session's spend limit.")
    if session.total_cost_usd >= limit:
        raise ValueError("This session has reached its estimated spend limit.")


def validate_paid_budget(
    store: SqliteStore, session_id: str, limit: float, *, expected: tuple[AutoTurnReceipt, ...] = (),
) -> None:
    """A frozen plan or an earlier metadata read cannot authorize a paid turn."""
    spent = store.verified_spend(session_id, expected=expected)
    if spent is None:
        raise ValueError(_UNVERIFIED_SPEND)
    if not valid_cost(limit):
        raise ValueError("Cannot evaluate this session's spend limit.")
    if spent >= Fraction(str(limit)):
        raise ValueError("This session has reached its estimated spend limit.")


def validate_provider_price(provider: ProviderName, model: str) -> None:
    if auto_turn_cost(provider, model, 1, 1) is None:
        raise ValueError(f"No pricing estimate for {provider.value}/{model}.")


@dataclass(frozen=True, slots=True)
class BridgeRunPlan:
    session_id: str
    participants: tuple[ProviderName, ...]
    turn_limit: int
    stop_phrase: str
    max_spend_usd: float | None
    _context_turns: int
    _chunk: WorkChunk
    _mission: MissionProfile
    _adapters: tuple[ProviderTurnAdapter, ...]

    def build_worker(self, seed: tuple[Turn, ...]) -> WorkerSession:
        """Freeze the selected context once, including any accepted ordinary draft."""
        seed = eligible_history(seed)
        if not seed or any(turn.session_id not in (None, self.session_id) for turn in seed):
            raise ValueError("Bridge Auto requires committed context from the selected session.")
        context = tuple(replace(turn) for turn in seed[-self._context_turns:])
        if len(context) + self.turn_limit - 1 > MAX_CONTEXT_TURNS:
            raise ValueError("The selected session context changed. Recheck the Auto turn limit.")
        adapters = dict(zip(self.participants, self._adapters, strict=True))

        def executor(name: str) -> ProviderTurnAdapter:
            return adapters[ProviderName(name)]

        return WorkerSession(
            self._chunk, self._mission, typed_executor_factory=executor, seed_turns=context,
        )


def plan_bridge_auto(
    config: ProgramSettings, session: SessionInfo | None, history: tuple[Turn, ...], draft: str,
    *, has_unpriced_turns: bool = False,
) -> BridgeRunPlan:
    """Validate without committing an operator message or opening a provider connection."""
    if session is None or not session.id:
        raise ValueError("Select or create a session first.")
    if any(turn.session_id not in (None, session.id) for turn in history):
        raise ValueError("The committed history belongs to a different session.")
    if is_command(draft):
        raise ValueError("Run this command locally.")
    history = eligible_history(history)
    if not history and not draft.strip():
        raise ValueError("Enter a message to begin a new conversation.")
    if config.turn_policy != TurnPolicy.BRIDGE:
        raise ValueError("Bridge Auto requires the Bridge policy.")
    validate_auto_turn_limit(config.max_bridge_turns)
    if config.max_output_tokens < 1 or config.context_turns < 1:
        raise ValueError("Set positive output and context limits.")
    initial_count = min(len(history) + bool(draft.strip()), config.context_turns)
    if initial_count + config.max_bridge_turns - 1 > MAX_CONTEXT_TURNS:
        raise ValueError(
            f"The selected context plus planned turns exceeds the {MAX_CONTEXT_TURNS}-turn "
            "provider context limit. Reduce the context size or the Auto turn limit."
        )

    participants = ordered_bridge_participants(config)
    adapters = tuple(build_turn_adapter(p, config, ()) for p in participants)
    for provider, adapter in zip(participants, adapters, strict=True):
        if not adapter.dispatch_model_id.strip():
            raise ValueError(f"Select a valid runtime model for {provider.value} in Settings.")
    limit = config.max_spend_usd
    if limit is not None:
        paid = any(provider != ProviderName.OLLAMA for provider in participants)
        validate_session_budget(session, limit, has_unpriced_turns and paid)
        for provider, adapter in zip(participants, adapters, strict=True):
            validate_provider_price(provider, adapter.dispatch_model_id)

    chunk, profile = manual_turn_mission(participants[0], config)
    chunk = replace(chunk, parent_job_id="bridge-auto", title="Bridge Auto", objective=session.objective)
    profile = replace(
        profile, goal=session.objective, autonomous=True, max_auto_turns=config.max_bridge_turns,
        provider_rotation=tuple(p.value for p in participants), stop_phrase=config.stop_phrase.strip(),
    )
    return BridgeRunPlan(
        session.id, participants, profile.max_auto_turns, profile.stop_phrase, limit,
        config.context_turns, chunk, profile, adapters,
    )
