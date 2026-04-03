"""
services/sampling_resolver.py
──────────────────────────────
Upstream sampling safety envelope for ATTICUS v5.0.0-beta.1.2.

Resolves symbolic HeatLevel/TopPLevel enums to numeric temperature/top_p
values immediately before provider dispatch.  Implements a fail-closed
matrix: illegal combinations are clamped to safe defaults with logged
reasons.

This is the single source of truth for sampling resolution.  Provider
payloads consume the resolved numeric values; operator UI consumes
only the symbolic enums.

Rules:
- HOT_SAFE + any non-default TopPLevel → clamp to DEFAULT_OFF
- Resolver output is the sole input to provider payload construction
- Legacy float configs are normalized to the nearest safe symbolic state

This module does NOT import Tkinter.
"""
from __future__ import annotations

from dataclasses import dataclass

from core.logging_config import get_logger
from core.types import HeatLevel, TopPLevel

log = get_logger("sampling_resolver")

# ── Symbolic → numeric mapping ──────────────────────────────────────────

_TEMPERATURE_MAP: dict[HeatLevel, float] = {
    HeatLevel.LOW: 0.2,
    HeatLevel.MID: 0.5,
    HeatLevel.HOT_SAFE: 0.7,
}

_TOP_P_MAP: dict[TopPLevel, float | None] = {
    TopPLevel.DEFAULT_OFF: None,
    TopPLevel.NARROW: 0.8,
    TopPLevel.WIDE_SAFE: 0.9,
}


@dataclass(frozen=True, slots=True)
class ResolvedSampling:
    """Result of resolving symbolic sampling controls to numeric values."""

    heat_level: HeatLevel
    top_p_level: TopPLevel
    temperature: float | None
    top_p: float | None
    clamped: bool
    clamp_reason: str | None


def resolve_sampling(
    *,
    provider_id: str,
    model_id: str,
    heat_level: HeatLevel | str,
    top_p_level: TopPLevel | str,
) -> ResolvedSampling:
    """Resolve symbolic sampling controls to numeric provider values.

    Implements the fail-closed safety matrix:
    - HOT_SAFE + non-DEFAULT_OFF → clamp top_p to DEFAULT_OFF
    - Unknown enum values → clamp to MID / DEFAULT_OFF

    Returns a ResolvedSampling with both symbolic and numeric values,
    plus clamping metadata for audit logging.
    """
    # Normalize string inputs to enum values safely
    try:
        heat = HeatLevel(heat_level) if isinstance(heat_level, str) else heat_level
    except ValueError:
        log.warning("Unknown heat_level %r, clamping to MID", heat_level)
        heat = HeatLevel.MID

    try:
        top_p = TopPLevel(top_p_level) if isinstance(top_p_level, str) else top_p_level
    except ValueError:
        log.warning("Unknown top_p_level %r, clamping to DEFAULT_OFF", top_p_level)
        top_p = TopPLevel.DEFAULT_OFF

    clamped = False
    clamp_reason: str | None = None

    # Fail-closed matrix: HOT_SAFE forces DEFAULT_OFF top_p
    if heat is HeatLevel.HOT_SAFE and top_p is not TopPLevel.DEFAULT_OFF:
        log.warning(
            "Illegal combo: heat=%s + top_p=%s → clamping top_p to DEFAULT_OFF "
            "(provider=%s model=%s)",
            heat.value, top_p.value, provider_id, model_id,
        )
        top_p = TopPLevel.DEFAULT_OFF
        clamped = True
        clamp_reason = "hot_safe_forces_default_off_top_p"

    resolved_temp = _TEMPERATURE_MAP.get(heat, 0.5)
    resolved_top_p = _TOP_P_MAP.get(top_p)

    log.debug(
        "Sampling resolved: heat=%s→%.2f top_p=%s→%s clamped=%s "
        "(provider=%s model=%s)",
        heat.value, resolved_temp,
        top_p.value, resolved_top_p,
        clamped, provider_id, model_id,
    )

    return ResolvedSampling(
        heat_level=heat,
        top_p_level=top_p,
        temperature=resolved_temp,
        top_p=resolved_top_p,
        clamped=clamped,
        clamp_reason=clamp_reason,
    )


# ── Legacy float normalization ──────────────────────────────────────────

def normalize_legacy_temperature(value: float | None) -> HeatLevel:
    """Map a legacy numeric temperature to the nearest safe HeatLevel.

    Threshold bands:
      <= 0.35 → LOW
      <= 0.60 → MID
      > 0.60  → HOT_SAFE
    """
    if value is None:
        return HeatLevel.MID
    if value <= 0.35:
        return HeatLevel.LOW
    if value <= 0.60:
        return HeatLevel.MID
    return HeatLevel.HOT_SAFE


def normalize_legacy_top_p(value: float | None) -> TopPLevel:
    """Map a legacy numeric top_p to the nearest safe TopPLevel.

    Threshold bands:
      None or <= 0.0 → DEFAULT_OFF
      <= 0.85        → NARROW
      > 0.85         → WIDE_SAFE

    Note: legacy top_p=1.0 (the OpenAI default meaning "no filtering")
    maps to DEFAULT_OFF since it effectively means "provider default."
    """
    if value is None:
        return TopPLevel.DEFAULT_OFF
    if value <= 0.0 or value >= 0.99:
        # 0.0 = off, 1.0 = full range = effectively off
        return TopPLevel.DEFAULT_OFF
    if value <= 0.85:
        return TopPLevel.NARROW
    return TopPLevel.WIDE_SAFE


def normalize_legacy_config_sampling(
    temperature: float | None,
    top_p: float | None,
    *,
    source: str = "unknown",
) -> tuple[HeatLevel, TopPLevel]:
    """Normalize a legacy float config pair to safe symbolic state.

    If the resulting combination is illegal, clamps to fail-closed default.
    Logs all normalization actions.
    """
    heat = normalize_legacy_temperature(temperature)
    top_p_level = normalize_legacy_top_p(top_p)

    # Enforce fail-closed matrix
    if heat is HeatLevel.HOT_SAFE and top_p_level is not TopPLevel.DEFAULT_OFF:
        log.warning(
            "Legacy config normalization: temperature=%.2f (→%s) + "
            "top_p=%.2f (→%s) is illegal; clamping top_p to DEFAULT_OFF  "
            "[source=%s]",
            temperature or 0.0, heat.value,
            top_p or 0.0, top_p_level.value,
            source,
        )
        top_p_level = TopPLevel.DEFAULT_OFF

    if temperature is not None or top_p is not None:
        log.info(
            "Legacy sampling normalized: temp=%.2f→%s top_p=%.2f→%s  [source=%s]",
            temperature or 0.0, heat.value,
            top_p or 0.0, top_p_level.value,
            source,
        )

    return heat, top_p_level
