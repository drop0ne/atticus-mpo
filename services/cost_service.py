"""
services/cost_service.py
────────────────────────
Aggregates token usage and estimates session costs from LoopEngine TurnMetrics.

When ``input_tokens`` and ``output_tokens`` are available on TurnMetrics
(Sprint a23+), uses them directly. Falls back to ``token_count`` treated
as output-token usage when granular fields are absent (backward compat).
"""

from __future__ import annotations

from fractions import Fraction

from core.logging_config import get_logger
from core.trace_context import trace_fields
from services.loop_engine import TurnMetrics
from services.tts_service import TTSSpendEstimate

log = get_logger("cost_service")

_PRICING_CATALOG: dict[str, dict[str, float]] = {
    # OpenAI standard pricing (short-context)
    "openai:gpt-5.4": {"input": 2.50, "output": 15.00},
    "openai:gpt-5.4-mini": {"input": 0.75, "output": 4.50},
    "openai:gpt-5.4-nano": {"input": 0.20, "output": 1.25},
    # Legacy / compatibility fallback retained for older saved configs.
    "openai:gpt-4o": {"input": 5.0, "output": 15.0},
    "openai:gpt-4o-mini": {"input": 0.15, "output": 0.60},
    # Anthropic base pricing
    "anthropic:claude-sonnet-4-6": {"input": 3.0, "output": 15.0},
    "anthropic:claude-opus-4-6": {"input": 5.0, "output": 25.0},
    "anthropic:claude-haiku-4-5-20251001": {"input": 1.0, "output": 5.0},
    # Gemini standard pricing baselines
    "gemini:gemini-2.5-pro": {"input": 1.25, "output": 10.0},
    "gemini:gemini-2.5-flash": {"input": 0.30, "output": 2.50},
    "gemini:gemini-2.5-flash-lite": {"input": 0.10, "output": 0.40},
}


class CostService:
    """Aggregates session token and cost telemetry."""

    def __init__(self) -> None:
        self.total_input_tokens: int = 0
        self.total_output_tokens: int = 0
        self.session_total_cost: float = 0.0
        self.total_tts_input_tokens: int = 0
        self.total_tts_cost_usd: float = 0.0

    def reset(self) -> None:
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.session_total_cost = 0.0
        self.total_tts_input_tokens = 0
        self.total_tts_cost_usd = 0.0

    def restore(
        self,
        *,
        total_input_tokens: int,
        total_output_tokens: int,
        session_total_cost: float,
    ) -> None:
        self.total_input_tokens = max(0, int(total_input_tokens))
        self.total_output_tokens = max(0, int(total_output_tokens))
        self.session_total_cost = max(0.0, float(session_total_cost))
        self.total_tts_input_tokens = 0
        self.total_tts_cost_usd = 0.0

    @property
    def grand_total_cost_usd(self) -> float:
        return self.session_total_cost + self.total_tts_cost_usd

    def add_turn_metrics(self, provider_id: str, model_id: str, metrics: TurnMetrics) -> float:
        """Consume LoopEngine telemetry and return the estimated cost for one turn."""
        if metrics.estimated_cost_usd is not None:
            cost = metrics.estimated_cost_usd
        else:
            key = f"{provider_id.lower()}:{model_id.lower()}"
            rates = _PRICING_CATALOG.get(key)
            if rates is None:
                if key.startswith("openai:gpt-5.4"):
                    rates = _PRICING_CATALOG["openai:gpt-5.4"]
                elif key.startswith("anthropic:claude-sonnet-4-6"):
                    rates = _PRICING_CATALOG["anthropic:claude-sonnet-4-6"]
                elif key.startswith("anthropic:claude-opus-4-6"):
                    rates = _PRICING_CATALOG["anthropic:claude-opus-4-6"]
                elif key.startswith("anthropic:claude-haiku-4-5"):
                    rates = _PRICING_CATALOG["anthropic:claude-haiku-4-5-20251001"]
                elif key.startswith("gemini:gemini-2.5-pro"):
                    rates = _PRICING_CATALOG["gemini:gemini-2.5-pro"]
                elif key.startswith("gemini:gemini-2.5-flash-lite"):
                    rates = _PRICING_CATALOG["gemini:gemini-2.5-flash-lite"]
                elif key.startswith("gemini:gemini-2.5-flash"):
                    rates = _PRICING_CATALOG["gemini:gemini-2.5-flash"]
                else:
                    rates = {"input": 0.0, "output": 0.0}
            in_tok = metrics.input_tokens or 0
            out_tok = metrics.output_tokens if metrics.output_tokens is not None else (metrics.token_count or 0)
            cost = (
                (in_tok / 1_000_000.0) * rates["input"]
                + (out_tok / 1_000_000.0) * rates["output"]
            )

        in_count = metrics.input_tokens or 0
        out_count = metrics.output_tokens if metrics.output_tokens is not None else (metrics.token_count or 0)
        self.total_input_tokens += in_count
        self.total_output_tokens += out_count
        self.session_total_cost += cost
        log.debug(
            "Cost aggregated for %s/%s: +$%0.6f (session total: $%0.6f, in=%d, out=%d)  %s",
            provider_id,
            model_id,
            cost,
            self.session_total_cost,
            in_count,
            out_count,
            trace_fields(),
        )
        return cost

    def add_tts_estimate(self, estimate: TTSSpendEstimate) -> None:
        self.total_tts_input_tokens += estimate.input_tokens_est
        self.total_tts_cost_usd += estimate.cost_usd_est
        log.debug(
            "TTS Cost aggregated: +$%0.6f (TTS Total: $%0.6f, Grand Total: $%0.6f)  %s",
            estimate.cost_usd_est,
            self.total_tts_cost_usd,
            self.grand_total_cost_usd,
            trace_fields(),
        )


def estimate_turn_cost(
    provider_id: str,
    model_id: str,
    input_tokens: int,
    output_tokens: int,
) -> float:
    """Estimate cost for a single turn using the pricing catalog.

    Standalone function usable as a callback for WorkerSession budget
    enforcement without importing CostService or TurnMetrics.
    """
    key = f"{provider_id.lower()}:{model_id.lower()}"
    rates = _PRICING_CATALOG.get(key)
    if rates is None:
        # Fuzzy prefix matching (same logic as CostService.add_turn_metrics)
        for prefix, fallback_key in (
            ("openai:gpt-5.4", "openai:gpt-5.4"),
            ("anthropic:claude-sonnet-4-6", "anthropic:claude-sonnet-4-6"),
            ("anthropic:claude-opus-4-6", "anthropic:claude-opus-4-6"),
            ("anthropic:claude-haiku-4-5", "anthropic:claude-haiku-4-5-20251001"),
            ("gemini:gemini-2.5-pro", "gemini:gemini-2.5-pro"),
            ("gemini:gemini-2.5-flash-lite", "gemini:gemini-2.5-flash-lite"),
            ("gemini:gemini-2.5-flash", "gemini:gemini-2.5-flash"),
        ):
            if key.startswith(prefix):
                rates = _PRICING_CATALOG[fallback_key]
                break
        if rates is None:
            rates = {"input": 0.0, "output": 0.0}
    # Price the whole turn at the decimal catalog rates before converting to
    # the receipt's float. Dividing a single token first can understate its cost.
    amount = input_tokens * Fraction(str(rates["input"])) + output_tokens * Fraction(str(rates["output"]))
    return float(amount / 1_000_000)
