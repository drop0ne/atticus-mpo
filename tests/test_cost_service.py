from __future__ import annotations

from services.cost_service import CostService
from services.loop_engine import TurnMetrics
from services.tts_service import TTSSpendEstimate


def test_add_turn_metrics_uses_explicit_estimated_cost_when_present() -> None:
    svc = CostService()
    metrics = TurnMetrics(
        provider="openai",
        turn_number=1,
        success=True,
        latency_ms=10,
        token_count=100,
        estimated_cost_usd=0.1234,
    )

    cost = svc.add_turn_metrics("openai", "gpt-4o", metrics)

    assert cost == 0.1234
    assert svc.total_input_tokens == 0
    assert svc.total_output_tokens == 100
    assert svc.session_total_cost == 0.1234


def test_add_turn_metrics_falls_back_to_output_token_estimate() -> None:
    svc = CostService()
    metrics = TurnMetrics(
        provider="openai",
        turn_number=2,
        success=True,
        latency_ms=10,
        token_count=2_000_000,
        estimated_cost_usd=None,
    )

    cost = svc.add_turn_metrics("openai", "gpt-4o", metrics)

    assert cost == 30.0
    assert svc.total_input_tokens == 0
    assert svc.total_output_tokens == 2_000_000
    assert svc.session_total_cost == 30.0


# ── Sprint a23: granular token fields ────────────────────────────────────────


def test_cost_service_uses_granular_tokens_when_available() -> None:
    svc = CostService()
    metrics = TurnMetrics(
        provider="openai",
        turn_number=1,
        success=True,
        latency_ms=10,
        token_count=None,
        estimated_cost_usd=None,
        input_tokens=1_000_000,
        output_tokens=500_000,
        model_id="gpt-4o",
    )

    cost = svc.add_turn_metrics("openai", "gpt-4o", metrics)

    # 1M input * 5.0/1M + 500K output * 15.0/1M = 5.0 + 7.5 = 12.5
    assert abs(cost - 12.5) < 0.001
    assert svc.total_input_tokens == 1_000_000
    assert svc.total_output_tokens == 500_000


def test_cost_service_falls_back_to_token_count_when_no_granular() -> None:
    """Backward compat: when output_tokens is None, falls back to token_count."""
    svc = CostService()
    metrics = TurnMetrics(
        provider="openai",
        turn_number=1,
        success=True,
        latency_ms=10,
        token_count=2_000_000,
        estimated_cost_usd=None,
        # input_tokens=None, output_tokens=None — defaults
    )

    cost = svc.add_turn_metrics("openai", "gpt-4o", metrics)

    # Falls back: 0 input + 2M output * 15.0/1M = 30.0
    assert cost == 30.0
    assert svc.total_input_tokens == 0
    assert svc.total_output_tokens == 2_000_000


def test_cost_service_prefers_explicit_cost_over_granular() -> None:
    svc = CostService()
    metrics = TurnMetrics(
        provider="openai",
        turn_number=1,
        success=True,
        latency_ms=10,
        token_count=100,
        estimated_cost_usd=0.5,
        input_tokens=50,
        output_tokens=100,
    )

    cost = svc.add_turn_metrics("openai", "gpt-4o", metrics)

    assert cost == 0.5
    assert svc.total_input_tokens == 50
    assert svc.total_output_tokens == 100


def test_add_turn_metrics_supports_gpt54_rates() -> None:
    svc = CostService()
    metrics = TurnMetrics(
        provider="openai",
        turn_number=1,
        success=True,
        latency_ms=10,
        token_count=None,
        estimated_cost_usd=None,
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        model_id="gpt-5.4",
    )

    cost = svc.add_turn_metrics("openai", "gpt-5.4", metrics)

    assert abs(cost - 17.5) < 0.001


def test_add_tts_estimate_accumulates_without_touching_llm_counts() -> None:
    svc = CostService()
    svc.restore(total_input_tokens=10, total_output_tokens=5, session_total_cost=1.25)
    svc.add_tts_estimate(TTSSpendEstimate(input_tokens_est=20, cost_usd_est=0.5))
    assert svc.total_input_tokens == 10
    assert svc.total_output_tokens == 5
    assert svc.total_tts_input_tokens == 20
    assert abs(svc.total_tts_cost_usd - 0.5) < 1e-9
    assert abs(svc.grand_total_cost_usd - 1.75) < 1e-9
