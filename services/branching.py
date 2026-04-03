"""
services/branching.py
─────────────────────
Deterministic branch evaluation for ATTICUS orchestration.

Pure functions — no side effects, no exceptions raised during evaluation.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from core.execution_plan import (
    BranchCondition,
    BranchRule,
    MetricThresholdCondition,
    RegexMatchCondition,
    StructuredFieldCondition,
)
from core.logging_config import get_logger
from services.loop_engine import TurnMetrics

log = get_logger("branching")


@dataclass(frozen=True, slots=True)
class TurnOutcome:
    """Normalized view of a completed turn for branch evaluation."""

    text: str
    structured_data: dict[str, Any] | None
    metrics: TurnMetrics | None


# ── Structured data extraction ───────────────────────────────────────────────


def extract_structured_data(text: str) -> dict[str, Any] | None:
    """Extract a JSON dict from turn text using a 3-step failsafe.

    1. Try ``json.loads(text)`` on the entire text.
    2. Try extracting a fenced ``json`` code block.
    3. Return None.

    Never raises.
    """
    # Step 1: try full text
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, ValueError):
        pass

    # Step 2: try fenced json block
    match = re.search(r"```json\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(1))
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, ValueError):
            pass

    return None


# ── Condition evaluation ─────────────────────────────────────────────────────


def _compare(actual: float, operator: str, expected: float) -> bool:
    """Numeric comparison.  Returns False for unknown operators."""
    if operator == "<":
        return actual < expected
    if operator == "<=":
        return actual <= expected
    if operator == ">":
        return actual > expected
    if operator == ">=":
        return actual >= expected
    if operator == "==":
        return actual == expected
    if operator == "!=":
        return actual != expected
    return False


def _resolve_field_path(data: dict[str, Any], path: str) -> Any:
    """Walk a dot-separated path into a dict.  Returns _MISSING on failure."""
    current: Any = data
    for key in path.split("."):
        if not isinstance(current, dict) or key not in current:
            return _MISSING
        current = current[key]
    return current


class _MissingSentinel:
    """Sentinel for unresolved field paths."""


_MISSING = _MissingSentinel()


def evaluate_condition(condition: BranchCondition, outcome: TurnOutcome) -> bool:
    """Evaluate a single condition against a turn outcome.

    Deterministic and total — always returns a bool, never raises.
    """
    try:
        if isinstance(condition, MetricThresholdCondition):
            if outcome.metrics is None:
                return False
            actual = getattr(outcome.metrics, condition.field, None)
            if actual is None:
                return False
            return _compare(float(actual), condition.operator, condition.value)

        if isinstance(condition, RegexMatchCondition):
            return bool(re.search(condition.pattern, outcome.text, flags=condition.flags))

        if isinstance(condition, StructuredFieldCondition):
            if outcome.structured_data is None:
                return False
            actual = _resolve_field_path(outcome.structured_data, condition.field_path)
            if isinstance(actual, _MissingSentinel):
                return False
            # Coerce to comparable types
            expected = condition.value
            if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
                return _compare(float(actual), condition.operator, float(expected))
            if isinstance(expected, bool) and isinstance(actual, bool):
                if condition.operator == "==":
                    return actual == expected
                if condition.operator == "!=":
                    return actual != expected
                return False
            # String comparison
            if condition.operator == "==":
                return str(actual) == str(expected)
            if condition.operator == "!=":
                return str(actual) != str(expected)
            return False

    except Exception:  # condition eval safety-net — must not crash routing
        log.debug("Condition evaluation failed safely", exc_info=True)
        return False

    return False


# ── Rule evaluation ──────────────────────────────────────────────────────────


def evaluate_branch_rules(
    rules: tuple[BranchRule, ...],
    outcome: TurnOutcome,
    current_provider: str,
) -> str | None:
    """Evaluate branch rules against a turn outcome.

    Rules are sorted by ``priority`` ascending; first match wins.
    Respects ``source_provider`` — None matches any provider.
    Returns the ``target_provider`` of the first matching rule, or None.
    Never raises.
    """
    try:
        sorted_rules = sorted(rules, key=lambda r: r.priority)
        for rule in sorted_rules:
            if rule.source_provider is not None and rule.source_provider != current_provider:
                continue
            if evaluate_condition(rule.condition, outcome):
                log.info(
                    "Branch rule matched: provider=%s → target=%s (condition=%s)",
                    current_provider,
                    rule.target_provider,
                    type(rule.condition).__name__,
                )
                return rule.target_provider
    except Exception:  # branch rule eval safety-net — must not crash turn routing
        log.debug("Branch rule evaluation failed safely", exc_info=True)

    return None
