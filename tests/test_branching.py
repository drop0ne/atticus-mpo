"""tests/test_branching.py — TurnOutcome, parser, condition & rule evaluation."""

from __future__ import annotations

import re

import pytest

from core.execution_plan import (
    BranchRule,
    MetricThresholdCondition,
    RegexMatchCondition,
    StructuredFieldCondition,
)
from services.branching import (
    TurnOutcome,
    evaluate_branch_rules,
    evaluate_condition,
    extract_structured_data,
)
from services.loop_engine import TurnMetrics

# ── extract_structured_data ──────────────────────────────────────────────────


class TestExtractStructuredData:
    def test_valid_json_object(self) -> None:
        assert extract_structured_data('{"score": 3, "action": "rewrite"}') == {
            "score": 3,
            "action": "rewrite",
        }

    def test_valid_json_array_returns_none(self) -> None:
        """JSON arrays are not dicts — should return None."""
        assert extract_structured_data("[1, 2, 3]") is None

    def test_invalid_json_returns_none(self) -> None:
        assert extract_structured_data("this is not json at all") is None

    def test_empty_string_returns_none(self) -> None:
        assert extract_structured_data("") is None

    def test_fenced_json_block(self) -> None:
        text = 'Here is analysis:\n```json\n{"verdict": "pass"}\n```\nDone.'
        assert extract_structured_data(text) == {"verdict": "pass"}

    def test_fenced_json_with_nested_braces(self) -> None:
        text = '```json\n{"a": {"b": 1}}\n```'
        assert extract_structured_data(text) == {"a": {"b": 1}}

    def test_fenced_json_invalid_content(self) -> None:
        text = "```json\nnot valid json\n```"
        assert extract_structured_data(text) is None

    def test_fenced_json_array_returns_none(self) -> None:
        text = "```json\n[1, 2]\n```"
        assert extract_structured_data(text) is None

    def test_plain_text_with_no_json(self) -> None:
        assert extract_structured_data("The quick brown fox jumps over the lazy dog") is None

    def test_full_text_takes_priority_over_fenced(self) -> None:
        """If the entire text is valid JSON, fenced block is never tried."""
        result = extract_structured_data('{"top": true}')
        assert result == {"top": True}


# ── TurnOutcome ──────────────────────────────────────────────────────────────


class TestTurnOutcome:
    def test_frozen(self) -> None:
        outcome = TurnOutcome(text="hi", structured_data=None, metrics=None)
        with pytest.raises(AttributeError):
            outcome.text = "bye"  # type: ignore[misc]

    def test_with_structured_data(self) -> None:
        outcome = TurnOutcome(
            text='{"x": 1}',
            structured_data={"x": 1},
            metrics=None,
        )
        assert outcome.structured_data == {"x": 1}


# ── MetricThresholdCondition ─────────────────────────────────────────────────


class TestMetricThresholdCondition:
    def _metrics(self, **kwargs: object) -> TurnMetrics:
        defaults: dict[str, object] = {
            "provider": "openai",
            "turn_number": 1,
            "success": True,
            "latency_ms": 100,
            "token_count": 50,
            "estimated_cost_usd": None,
        }
        defaults.update(kwargs)
        return TurnMetrics(**defaults)  # type: ignore[arg-type]

    def test_less_than_true(self) -> None:
        cond = MetricThresholdCondition(field="latency_ms", operator="<", value=200)
        outcome = TurnOutcome(text="", structured_data=None, metrics=self._metrics(latency_ms=100))
        assert evaluate_condition(cond, outcome) is True

    def test_less_than_false(self) -> None:
        cond = MetricThresholdCondition(field="latency_ms", operator="<", value=50)
        outcome = TurnOutcome(text="", structured_data=None, metrics=self._metrics(latency_ms=100))
        assert evaluate_condition(cond, outcome) is False

    def test_greater_equal(self) -> None:
        cond = MetricThresholdCondition(field="token_count", operator=">=", value=50)
        outcome = TurnOutcome(text="", structured_data=None, metrics=self._metrics(token_count=50))
        assert evaluate_condition(cond, outcome) is True

    def test_equal(self) -> None:
        cond = MetricThresholdCondition(field="retry_count", operator="==", value=0)
        outcome = TurnOutcome(text="", structured_data=None, metrics=self._metrics())
        assert evaluate_condition(cond, outcome) is True

    def test_missing_field_returns_false(self) -> None:
        cond = MetricThresholdCondition(field="nonexistent_field", operator=">", value=0)
        outcome = TurnOutcome(text="", structured_data=None, metrics=self._metrics())
        assert evaluate_condition(cond, outcome) is False

    def test_none_metrics_returns_false(self) -> None:
        cond = MetricThresholdCondition(field="latency_ms", operator=">", value=0)
        outcome = TurnOutcome(text="", structured_data=None, metrics=None)
        assert evaluate_condition(cond, outcome) is False

    def test_invalid_operator_rejected(self) -> None:
        with pytest.raises(ValueError, match="Invalid operator"):
            MetricThresholdCondition(field="latency_ms", operator="~=", value=0)


# ── RegexMatchCondition ──────────────────────────────────────────────────────


class TestRegexMatchCondition:
    def test_match_found(self) -> None:
        cond = RegexMatchCondition(pattern=r"\[\[STOP\]\]")
        outcome = TurnOutcome(text="Result: [[STOP]] done", structured_data=None, metrics=None)
        assert evaluate_condition(cond, outcome) is True

    def test_no_match(self) -> None:
        cond = RegexMatchCondition(pattern=r"ERROR")
        outcome = TurnOutcome(text="all good", structured_data=None, metrics=None)
        assert evaluate_condition(cond, outcome) is False

    def test_case_insensitive_flag(self) -> None:
        cond = RegexMatchCondition(pattern=r"rewrite", flags=re.IGNORECASE)
        outcome = TurnOutcome(text="Please REWRITE this", structured_data=None, metrics=None)
        assert evaluate_condition(cond, outcome) is True


# ── StructuredFieldCondition ─────────────────────────────────────────────────


class TestStructuredFieldCondition:
    def test_numeric_less_than(self) -> None:
        cond = StructuredFieldCondition(field_path="score", operator="<", value=4)
        outcome = TurnOutcome(text="", structured_data={"score": 3}, metrics=None)
        assert evaluate_condition(cond, outcome) is True

    def test_numeric_equal(self) -> None:
        cond = StructuredFieldCondition(field_path="score", operator="==", value=5)
        outcome = TurnOutcome(text="", structured_data={"score": 5}, metrics=None)
        assert evaluate_condition(cond, outcome) is True

    def test_string_equal(self) -> None:
        cond = StructuredFieldCondition(field_path="action", operator="==", value="rewrite")
        outcome = TurnOutcome(text="", structured_data={"action": "rewrite"}, metrics=None)
        assert evaluate_condition(cond, outcome) is True

    def test_string_not_equal(self) -> None:
        cond = StructuredFieldCondition(field_path="action", operator="!=", value="accept")
        outcome = TurnOutcome(text="", structured_data={"action": "rewrite"}, metrics=None)
        assert evaluate_condition(cond, outcome) is True

    def test_nested_field_path(self) -> None:
        cond = StructuredFieldCondition(field_path="result.action", operator="==", value="retry")
        outcome = TurnOutcome(
            text="", structured_data={"result": {"action": "retry"}}, metrics=None,
        )
        assert evaluate_condition(cond, outcome) is True

    def test_missing_field_returns_false(self) -> None:
        cond = StructuredFieldCondition(field_path="missing", operator="==", value="x")
        outcome = TurnOutcome(text="", structured_data={"other": 1}, metrics=None)
        assert evaluate_condition(cond, outcome) is False

    def test_none_structured_data_returns_false(self) -> None:
        cond = StructuredFieldCondition(field_path="score", operator=">", value=0)
        outcome = TurnOutcome(text="", structured_data=None, metrics=None)
        assert evaluate_condition(cond, outcome) is False

    def test_bool_equal(self) -> None:
        cond = StructuredFieldCondition(field_path="done", operator="==", value=True)
        outcome = TurnOutcome(text="", structured_data={"done": True}, metrics=None)
        assert evaluate_condition(cond, outcome) is True

    def test_bool_not_equal(self) -> None:
        cond = StructuredFieldCondition(field_path="done", operator="!=", value=True)
        outcome = TurnOutcome(text="", structured_data={"done": False}, metrics=None)
        assert evaluate_condition(cond, outcome) is True

    def test_invalid_operator_rejected(self) -> None:
        with pytest.raises(ValueError, match="Invalid operator"):
            StructuredFieldCondition(field_path="x", operator="LIKE", value="y")


# ── evaluate_branch_rules ────────────────────────────────────────────────────


class TestEvaluateBranchRules:
    def test_first_match_wins(self) -> None:
        rules = (
            BranchRule(
                source_provider=None,
                condition=RegexMatchCondition(pattern="error"),
                target_provider="anthropic",
                priority=1,
            ),
            BranchRule(
                source_provider=None,
                condition=RegexMatchCondition(pattern=".*"),
                target_provider="gemini",
                priority=0,
            ),
        )
        outcome = TurnOutcome(text="error found", structured_data=None, metrics=None)
        # priority 0 (gemini) evaluates first, matches ".*"
        result = evaluate_branch_rules(rules, outcome, "openai")
        assert result == "gemini"

    def test_priority_ordering(self) -> None:
        rules = (
            BranchRule(
                source_provider=None,
                condition=RegexMatchCondition(pattern="specific"),
                target_provider="anthropic",
                priority=0,
            ),
            BranchRule(
                source_provider=None,
                condition=RegexMatchCondition(pattern=".*"),
                target_provider="gemini",
                priority=1,
            ),
        )
        outcome = TurnOutcome(text="specific text", structured_data=None, metrics=None)
        result = evaluate_branch_rules(rules, outcome, "openai")
        assert result == "anthropic"

    def test_source_provider_filter(self) -> None:
        rules = (
            BranchRule(
                source_provider="anthropic",
                condition=RegexMatchCondition(pattern=".*"),
                target_provider="openai",
                priority=0,
            ),
        )
        outcome = TurnOutcome(text="anything", structured_data=None, metrics=None)
        # Current provider is openai, rule only matches anthropic
        assert evaluate_branch_rules(rules, outcome, "openai") is None
        # Current provider is anthropic, rule matches
        assert evaluate_branch_rules(rules, outcome, "anthropic") == "openai"

    def test_source_provider_none_matches_all(self) -> None:
        rules = (
            BranchRule(
                source_provider=None,
                condition=RegexMatchCondition(pattern="match"),
                target_provider="gemini",
                priority=0,
            ),
        )
        outcome = TurnOutcome(text="match this", structured_data=None, metrics=None)
        assert evaluate_branch_rules(rules, outcome, "openai") == "gemini"
        assert evaluate_branch_rules(rules, outcome, "anthropic") == "gemini"

    def test_no_match_returns_none(self) -> None:
        rules = (
            BranchRule(
                source_provider=None,
                condition=RegexMatchCondition(pattern="IMPOSSIBLE_PATTERN_XYZ123"),
                target_provider="gemini",
                priority=0,
            ),
        )
        outcome = TurnOutcome(text="normal text", structured_data=None, metrics=None)
        assert evaluate_branch_rules(rules, outcome, "openai") is None

    def test_empty_rules_returns_none(self) -> None:
        outcome = TurnOutcome(text="anything", structured_data=None, metrics=None)
        assert evaluate_branch_rules((), outcome, "openai") is None

    def test_structured_branch_with_score(self) -> None:
        """The canonical use case: branch on JSON score < threshold."""
        rules = (
            BranchRule(
                source_provider=None,
                condition=StructuredFieldCondition(field_path="score", operator="<", value=4),
                target_provider="openai",
                priority=0,
            ),
        )
        outcome = TurnOutcome(
            text='{"score": 3}',
            structured_data={"score": 3},
            metrics=None,
        )
        assert evaluate_branch_rules(rules, outcome, "anthropic") == "openai"

    def test_structured_branch_no_match_above_threshold(self) -> None:
        rules = (
            BranchRule(
                source_provider=None,
                condition=StructuredFieldCondition(field_path="score", operator="<", value=4),
                target_provider="openai",
                priority=0,
            ),
        )
        outcome = TurnOutcome(
            text='{"score": 5}',
            structured_data={"score": 5},
            metrics=None,
        )
        assert evaluate_branch_rules(rules, outcome, "anthropic") is None
