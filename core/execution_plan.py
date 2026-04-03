"""
core/execution_plan.py
──────────────────────
Static execution plan and mutable run-state for ATTICUS loop orchestration.

The ExecutionPlan is frozen at run start — the operator cannot mutate it
while the LoopEngine is active.  RunState tracks mutable progress.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from core.logging_config import get_logger

log = get_logger("execution_plan")

# ── Enums ────────────────────────────────────────────────────────────────────


class RoutingMode(StrEnum):
    """How the loop engine selects the next provider."""

    SINGLE = "single"
    ROUND_ROBIN = "round_robin"
    MANUAL = "manual"


class StopReason(StrEnum):
    """Why a run halted."""

    MAX_TURNS = "max_turns"
    MANUAL_HALT = "manual_halt"
    NO_PARTICIPANTS = "no_participants"
    ERROR = "error"
    COMPLETED = "completed"


# ── Stop Rules ───────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class MaxTurnsRule:
    """Halt after a fixed number of turns."""

    rule_type: Literal["max_turns"] = "max_turns"
    value: int = 10


@dataclass(frozen=True, slots=True)
class ManualHaltRule:
    """Halt only on operator manual stop.  No automatic termination."""

    rule_type: Literal["manual_halt"] = "manual_halt"


@dataclass(frozen=True, slots=True)
class FallbackRoutingPolicy:
    """Optional, bounded fallback routing.

    When a provider turn fails, the engine may route the next turn once to
    ``fallback_provider``.  If that fallback attempt also fails, the run halts.
    """

    fallback_provider: str | None = None


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Optional, bounded retry behavior for a single provider turn."""

    max_attempts: int = 1
    retry_on_timeout: bool = False
    retry_on_error: bool = False


@dataclass(frozen=True, slots=True)
class CompressionPolicy:
    """Rules for periodic context summarization."""

    interval_turns: int
    compressor_provider: str
    preserve_prefix_turns: int = 1
    preserve_suffix_turns: int = 2

    def __post_init__(self) -> None:
        if self.interval_turns <= 0:
            raise ValueError("interval_turns must be > 0")
        if not self.compressor_provider.strip():
            raise ValueError("compressor_provider must be non-empty")
        if self.preserve_prefix_turns < 0:
            raise ValueError("preserve_prefix_turns must be >= 0")
        if self.preserve_suffix_turns < 0:
            raise ValueError("preserve_suffix_turns must be >= 0")


# ── Branch Conditions ────────────────────────────────────────────────────────

_VALID_NUMERIC_OPERATORS: frozenset[str] = frozenset({"<", "<=", ">", ">=", "=="})
_VALID_FIELD_OPERATORS: frozenset[str] = frozenset({"<", "<=", ">", ">=", "==", "!="})


@dataclass(frozen=True, slots=True)
class MetricThresholdCondition:
    """Check a numeric field on TurnMetrics against a threshold."""

    field: str
    operator: str
    value: float

    def __post_init__(self) -> None:
        if self.operator not in _VALID_NUMERIC_OPERATORS:
            raise ValueError(
                f"Invalid operator {self.operator!r}; "
                f"must be one of {sorted(_VALID_NUMERIC_OPERATORS)}"
            )


@dataclass(frozen=True, slots=True)
class RegexMatchCondition:
    """Check if a regex pattern matches the turn text."""

    pattern: str
    flags: int = 0


@dataclass(frozen=True, slots=True)
class StructuredFieldCondition:
    """Check a field in structured_data (JSON output) against a value."""

    field_path: str
    operator: str
    value: str | int | float | bool

    def __post_init__(self) -> None:
        if self.operator not in _VALID_FIELD_OPERATORS:
            raise ValueError(
                f"Invalid operator {self.operator!r}; "
                f"must be one of {sorted(_VALID_FIELD_OPERATORS)}"
            )


BranchCondition = MetricThresholdCondition | RegexMatchCondition | StructuredFieldCondition


@dataclass(frozen=True, slots=True)
class BranchRule:
    """Deterministic routing override evaluated after each turn.

    ``source_provider`` — None matches any provider.
    Rules are evaluated in ``priority`` order (ascending); first match wins.
    """

    source_provider: str | None
    condition: BranchCondition
    target_provider: str
    consume_turn_slot: bool = True
    priority: int = 0


# Union of all supported stop rules.  Extend this as new rules are added.
StopRule = MaxTurnsRule | ManualHaltRule


# ── Hard Safety Ceiling ──────────────────────────────────────────────────────
# Regardless of stop rules, no single run may exceed this many turns.
# This prevents runaway cost loops from misconfigured plans.
ABSOLUTE_MAX_TURNS: int = 50


# ── Execution Plan (frozen) ──────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class ExecutionPlan:
    """Static, immutable recipe for a run.

    Created by the operator before a loop starts.  Once the LoopEngine
    begins execution, the plan cannot be modified.
    """

    plan_id: str
    routing_mode: RoutingMode
    participant_order: tuple[str, ...]
    starter_provider: str | None = None
    stop_rules: tuple[StopRule, ...] = (MaxTurnsRule(value=10),)
    active_pack_id: str | None = None
    active_cell_ids: tuple[str, ...] = ()
    fallback_policy: FallbackRoutingPolicy | None = None
    retry_policy: RetryPolicy | None = None
    compression_policy: CompressionPolicy | None = None
    branch_rules: tuple[BranchRule, ...] = ()


def make_plan(
    *,
    routing_mode: RoutingMode,
    participant_order: tuple[str, ...],
    starter_provider: str | None = None,
    max_turns: int = 10,
    active_pack_id: str | None = None,
    active_cell_ids: tuple[str, ...] = (),
    fallback_policy: FallbackRoutingPolicy | None = None,
    retry_policy: RetryPolicy | None = None,
    compression_policy: CompressionPolicy | None = None,
    branch_rules: tuple[BranchRule, ...] = (),
) -> ExecutionPlan:
    """Convenience factory for creating an ExecutionPlan with common defaults."""
    rules: list[StopRule] = [MaxTurnsRule(value=min(max_turns, ABSOLUTE_MAX_TURNS))]
    return ExecutionPlan(
        plan_id=uuid.uuid4().hex[:12],
        routing_mode=routing_mode,
        participant_order=participant_order,
        starter_provider=starter_provider or (participant_order[0] if participant_order else None),
        stop_rules=tuple(rules),
        active_pack_id=active_pack_id,
        active_cell_ids=active_cell_ids,
        fallback_policy=fallback_policy,
        retry_policy=retry_policy,
        compression_policy=compression_policy,
        branch_rules=branch_rules,
    )


# ── Run State (mutable) ─────────────────────────────────────────────────────


@dataclass(slots=True)
class RunState:
    """Mutable tracking of an active ExecutionPlan.

    Only the LoopEngine should mutate this.  The UI reads it for display.
    """

    plan: ExecutionPlan
    current_turn_count: int = 0
    current_participant_index: int = 0
    is_halted: bool = False
    halt_reason: StopReason | None = None
    forced_next_provider: str | None = None

    def next_provider(self) -> str | None:
        """Return the next provider ID based on routing mode, or None if halted.

        If ``forced_next_provider`` is set (by branch evaluation or fallback
        routing), it is returned and consumed (cleared) in one step.
        """
        if self.is_halted:
            return None

        if self.forced_next_provider is not None:
            provider = self.forced_next_provider
            self.forced_next_provider = None
            return provider

        plan = self.plan
        if not plan.participant_order:
            return None

        if plan.routing_mode == RoutingMode.SINGLE:
            return plan.participant_order[0]

        if plan.routing_mode == RoutingMode.ROUND_ROBIN:
            idx = self.current_participant_index % len(plan.participant_order)
            return plan.participant_order[idx]

        if plan.routing_mode == RoutingMode.MANUAL:
            # In manual mode, the caller decides; return current participant
            idx = self.current_participant_index % len(plan.participant_order)
            return plan.participant_order[idx]

        return None

    def advance(self) -> None:
        """Advance to the next turn/participant.  Call after a turn completes."""
        self.current_turn_count += 1
        if self.plan.routing_mode == RoutingMode.ROUND_ROBIN:
            self.current_participant_index += 1

    def halt(self, reason: StopReason) -> None:
        """Mark the run as halted."""
        self.is_halted = True
        self.halt_reason = reason

    def should_stop(self) -> StopReason | None:
        """Check all stop rules and the hard safety ceiling.

        Returns the StopReason if the run should end, or None to continue.
        """
        # Hard safety ceiling — always enforced
        if self.current_turn_count >= ABSOLUTE_MAX_TURNS:
            return StopReason.MAX_TURNS

        for rule in self.plan.stop_rules:
            if isinstance(rule, MaxTurnsRule) and self.current_turn_count >= rule.value:
                return StopReason.MAX_TURNS
            # ManualHaltRule has no automatic trigger — it only responds
            # to the operator pressing "Stop"

        return None
