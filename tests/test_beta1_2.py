"""
tests/test_beta1_2.py
─────────────────────
v5.0.0-beta.1.2 acceptance tests:
  Part 1 — Domain enums and config model
  Part 2 — UI combobox behavior (headless-gated)
  Part 3 — Sampling resolver and fail-closed matrix
  Part 4 — Legacy config normalization
  Part 5 — Observability / anti-regression
"""
from __future__ import annotations

import pytest

from core.types import (
    APP_VERSION,
    HeatLevel,
    ProviderConfig,
    TopPLevel,
    WorkerConfigOverride,
)
from services.sampling_resolver import (
    normalize_legacy_config_sampling,
    normalize_legacy_temperature,
    normalize_legacy_top_p,
    resolve_sampling,
)

# ─────────────────── Part 1: Domain Enums & Config Model ─────────────────────


class TestDomainEnums:
    """HeatLevel and TopPLevel enums are string-backed and serializable."""

    def test_heat_level_values(self) -> None:
        assert HeatLevel.LOW == "low"
        assert HeatLevel.MID == "mid"
        assert HeatLevel.HOT_SAFE == "hot_safe"

    def test_top_p_level_values(self) -> None:
        assert TopPLevel.DEFAULT_OFF == "default_off"
        assert TopPLevel.NARROW == "narrow"
        assert TopPLevel.WIDE_SAFE == "wide_safe"

    def test_heat_level_from_string(self) -> None:
        assert HeatLevel("low") is HeatLevel.LOW
        assert HeatLevel("hot_safe") is HeatLevel.HOT_SAFE

    def test_top_p_level_from_string(self) -> None:
        assert TopPLevel("default_off") is TopPLevel.DEFAULT_OFF
        assert TopPLevel("narrow") is TopPLevel.NARROW

    def test_invalid_enum_raises(self) -> None:
        with pytest.raises(ValueError):
            HeatLevel("maximum_chaos")


class TestProviderConfigSymbolic:
    """ProviderConfig carries symbolic sampling fields."""

    def test_default_symbolic_values(self) -> None:
        pcfg = ProviderConfig()
        assert pcfg.heat_level == "mid"
        assert pcfg.top_p_level == "default_off"

    def test_symbolic_roundtrip(self) -> None:
        pcfg = ProviderConfig(heat_level="hot_safe", top_p_level="narrow")
        d = pcfg.to_dict()
        assert d["heat_level"] == "hot_safe"
        assert d["top_p_level"] == "narrow"
        restored = ProviderConfig.from_dict(d)
        assert restored.heat_level == "hot_safe"
        assert restored.top_p_level == "narrow"

    def test_from_dict_missing_symbolic(self) -> None:
        """Legacy configs without symbolic fields get safe defaults."""
        pcfg = ProviderConfig.from_dict({"temperature": 0.5})
        assert pcfg.heat_level == "mid"
        assert pcfg.top_p_level == "default_off"


class TestWorkerConfigOverrideSymbolic:
    """WorkerConfigOverride accepts symbolic sampling fields."""

    def test_default_none(self) -> None:
        override = WorkerConfigOverride()
        assert override.heat_level is None
        assert override.top_p_level is None

    def test_with_values(self) -> None:
        override = WorkerConfigOverride(heat_level="low", top_p_level="narrow")
        assert override.heat_level == "low"
        assert override.top_p_level == "narrow"


# ─────────────────── Part 3: Sampling Resolver ───────────────────────────────


class TestSamplingResolver:
    """Resolver maps symbolic states to numeric and enforces fail-closed matrix."""

    def test_low_default_off(self) -> None:
        r = resolve_sampling(
            provider_id="openai", model_id="gpt-5.4",
            heat_level=HeatLevel.LOW, top_p_level=TopPLevel.DEFAULT_OFF,
        )
        assert r.temperature == pytest.approx(0.2)
        assert r.top_p is None
        assert r.clamped is False

    def test_mid_narrow(self) -> None:
        r = resolve_sampling(
            provider_id="openai", model_id="gpt-5.4",
            heat_level=HeatLevel.MID, top_p_level=TopPLevel.NARROW,
        )
        assert r.temperature == pytest.approx(0.5)
        assert r.top_p == pytest.approx(0.8)
        assert r.clamped is False

    def test_mid_wide_safe(self) -> None:
        r = resolve_sampling(
            provider_id="openai", model_id="gpt-5.4",
            heat_level=HeatLevel.MID, top_p_level=TopPLevel.WIDE_SAFE,
        )
        assert r.temperature == pytest.approx(0.5)
        assert r.top_p == pytest.approx(0.9)
        assert r.clamped is False

    def test_hot_safe_default_off(self) -> None:
        r = resolve_sampling(
            provider_id="openai", model_id="gpt-5.4",
            heat_level=HeatLevel.HOT_SAFE, top_p_level=TopPLevel.DEFAULT_OFF,
        )
        assert r.temperature == pytest.approx(0.7)
        assert r.top_p is None
        assert r.clamped is False

    def test_hot_safe_clamps_narrow(self) -> None:
        """HOT_SAFE + NARROW → clamped to DEFAULT_OFF."""
        r = resolve_sampling(
            provider_id="openai", model_id="gpt-5.4",
            heat_level=HeatLevel.HOT_SAFE, top_p_level=TopPLevel.NARROW,
        )
        assert r.temperature == pytest.approx(0.7)
        assert r.top_p is None
        assert r.clamped is True
        assert r.clamp_reason == "hot_safe_forces_default_off_top_p"
        assert r.top_p_level is TopPLevel.DEFAULT_OFF

    def test_hot_safe_clamps_wide_safe(self) -> None:
        """HOT_SAFE + WIDE_SAFE → clamped to DEFAULT_OFF."""
        r = resolve_sampling(
            provider_id="anthropic", model_id="claude-sonnet-4-6",
            heat_level=HeatLevel.HOT_SAFE, top_p_level=TopPLevel.WIDE_SAFE,
        )
        assert r.clamped is True
        assert r.top_p is None

    def test_string_inputs(self) -> None:
        """Resolver accepts raw string inputs."""
        r = resolve_sampling(
            provider_id="openai", model_id="gpt-5.4",
            heat_level="low", top_p_level="narrow",
        )
        assert r.temperature == pytest.approx(0.2)
        assert r.top_p == pytest.approx(0.8)

    def test_unknown_heat_clamps_to_mid(self) -> None:
        r = resolve_sampling(
            provider_id="openai", model_id="gpt-5.4",
            heat_level="maximum_chaos", top_p_level="default_off",
        )
        assert r.heat_level is HeatLevel.MID
        assert r.temperature == pytest.approx(0.5)

    def test_unknown_top_p_clamps_to_default_off(self) -> None:
        r = resolve_sampling(
            provider_id="openai", model_id="gpt-5.4",
            heat_level="mid", top_p_level="nuclear",
        )
        assert r.top_p_level is TopPLevel.DEFAULT_OFF
        assert r.top_p is None

    def test_resolved_sampling_frozen(self) -> None:
        r = resolve_sampling(
            provider_id="openai", model_id="gpt-5.4",
            heat_level="mid", top_p_level="default_off",
        )
        with pytest.raises(AttributeError):
            r.temperature = 999.0  # type: ignore[misc]


# ─────────────────── Part 4: Legacy Config Normalization ─────────────────────


class TestLegacyNormalization:
    """Legacy float configs must normalize to safe symbolic states."""

    def test_low_temperature(self) -> None:
        assert normalize_legacy_temperature(0.1) is HeatLevel.LOW
        assert normalize_legacy_temperature(0.35) is HeatLevel.LOW

    def test_mid_temperature(self) -> None:
        assert normalize_legacy_temperature(0.5) is HeatLevel.MID
        assert normalize_legacy_temperature(0.6) is HeatLevel.MID

    def test_hot_safe_temperature(self) -> None:
        assert normalize_legacy_temperature(0.7) is HeatLevel.HOT_SAFE
        assert normalize_legacy_temperature(1.5) is HeatLevel.HOT_SAFE
        assert normalize_legacy_temperature(2.0) is HeatLevel.HOT_SAFE

    def test_none_temperature(self) -> None:
        assert normalize_legacy_temperature(None) is HeatLevel.MID

    def test_default_off_top_p(self) -> None:
        assert normalize_legacy_top_p(None) is TopPLevel.DEFAULT_OFF
        assert normalize_legacy_top_p(0.0) is TopPLevel.DEFAULT_OFF
        assert normalize_legacy_top_p(1.0) is TopPLevel.DEFAULT_OFF  # full range = off

    def test_narrow_top_p(self) -> None:
        assert normalize_legacy_top_p(0.5) is TopPLevel.NARROW
        assert normalize_legacy_top_p(0.8) is TopPLevel.NARROW
        assert normalize_legacy_top_p(0.85) is TopPLevel.NARROW

    def test_wide_safe_top_p(self) -> None:
        assert normalize_legacy_top_p(0.9) is TopPLevel.WIDE_SAFE
        assert normalize_legacy_top_p(0.95) is TopPLevel.WIDE_SAFE

    def test_legacy_combo_normalization(self) -> None:
        heat, top_p = normalize_legacy_config_sampling(0.5, 0.8)
        assert heat is HeatLevel.MID
        assert top_p is TopPLevel.NARROW

    def test_illegal_legacy_combo_clamped(self) -> None:
        """Legacy hot temp + non-default top_p → clamped."""
        heat, top_p = normalize_legacy_config_sampling(0.9, 0.8, source="test")
        assert heat is HeatLevel.HOT_SAFE
        assert top_p is TopPLevel.DEFAULT_OFF  # clamped from NARROW


# ─────────────────── Part 5: Anti-regression ─────────────────────────────────


class TestAntiRegression:
    """beta.1.1 downstream protections must remain intact."""

    def test_corruption_detection_still_present(self) -> None:
        from providers.openai_provider import _is_corrupted_content, _sanitize_content
        assert _is_corrupted_content("\x00" * 20 + "abc")
        assert _sanitize_content("Hello\x00World") == "HelloWorld"

    def test_session_turn_result_has_finish_reason(self) -> None:
        from core.session_executor import SessionTurnResult
        r = SessionTurnResult(success=True, finish_reason="stop", complete=True)
        assert r.finish_reason == "stop"
        assert r.complete is True

    def test_verification_hooks_present(self) -> None:
        from services.verification_hooks import (
            capture_verification_snapshot,
            get_live_verification_checklist,
        )
        assert callable(capture_verification_snapshot)
        assert len(get_live_verification_checklist()) >= 5


# ─────────────────── Version guard ───────────────────────────────────────────


class TestBeta12Version:
    def test_app_version(self) -> None:
        assert APP_VERSION.startswith("v5.0.0b")
