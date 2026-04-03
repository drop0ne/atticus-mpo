"""
tests/test_beta1_3.py
─────────────────────
v5.0.0-beta.1.3 acceptance tests:
  1 — Dispatch seam exclusivity (sentinel-value proof)
  2 — Production clamp propagation
  3 — Legacy bypass non-participation
  4 — Dispatch seam logging
  5 — Anti-regression for beta.1.1 / beta.1.2
"""
from __future__ import annotations

import logging
from unittest.mock import patch

import pytest

from core.session_executor import SessionTurnResult
from core.types import (
    APP_VERSION,
    HeatLevel,
    ProviderConfig,
    ProviderName,
    SecretStr,
    TopPLevel,
)
from services.sampling_resolver import ResolvedSampling, resolve_sampling

# ─────────────────── Helpers ──────────────────────────────────────────────────


def _make_pcfg(
    *,
    heat_level: str = "mid",
    top_p_level: str = "default_off",
) -> ProviderConfig:
    return ProviderConfig(
        temperature=0.7,
        top_p=1.0,
        heat_level=heat_level,
        top_p_level=top_p_level,
    )


# Sentinel values that no real resolver mapping would produce
_SENTINEL_TEMP = 0.31415
_SENTINEL_TOP_P = 0.27182

_SENTINEL_RESOLVED = ResolvedSampling(
    heat_level=HeatLevel.MID,
    top_p_level=TopPLevel.NARROW,
    temperature=_SENTINEL_TEMP,
    top_p=_SENTINEL_TOP_P,
    clamped=False,
    clamp_reason=None,
)


# ─────────────────── Test 1: Dispatch Seam Exclusivity ───────────────────────


class TestDispatchSeamExclusivity:
    """Sentinel test: resolver output must be the exclusive source of truth."""

    def test_sentinel_values_reach_provider_payload(self) -> None:
        """Patch resolve_sampling to return sentinel numerics.

        If the dispatch config uses the sentinel values (not any legacy
        fallback), the resolver is proven exclusive.
        """
        from services.session_turn_adapter import ProviderTurnAdapter

        pcfg = _make_pcfg(heat_level="mid", top_p_level="narrow")
        adapter = ProviderTurnAdapter(
            provider_name=ProviderName.OPENAI,
            api_key=SecretStr("test"),
            model_id="gpt-5.4",
            provider_config=pcfg,
            max_output_tokens=1000,
            context_turns=5,
            stream=False,
        )

        with patch("services.session_turn_adapter.resolve_sampling", return_value=_SENTINEL_RESOLVED):
            dispatch_cfg = adapter._resolve_dispatch_config()

        # The dispatch config MUST carry the sentinel values
        assert dispatch_cfg.temperature == pytest.approx(_SENTINEL_TEMP)
        assert dispatch_cfg.top_p == pytest.approx(_SENTINEL_TOP_P)
        # BUG-007: Providers now read fields directly; verify enabled flags are set correctly
        assert dispatch_cfg.temperature_enabled is True
        assert dispatch_cfg.top_p_enabled is True

    def test_sentinel_survives_full_config_path(self) -> None:
        """Verify original pcfg values do NOT appear in dispatch config."""
        from services.session_turn_adapter import ProviderTurnAdapter

        # Original config has different values than sentinel
        pcfg = ProviderConfig(
            temperature=1.5,
            top_p=0.3,
            heat_level="mid",
            top_p_level="narrow",
        )
        adapter = ProviderTurnAdapter(
            provider_name=ProviderName.OPENAI,
            api_key=SecretStr("test"),
            model_id="gpt-5.4",
            provider_config=pcfg,
            max_output_tokens=1000,
            context_turns=5,
            stream=False,
        )

        with patch("services.session_turn_adapter.resolve_sampling", return_value=_SENTINEL_RESOLVED):
            dispatch_cfg = adapter._resolve_dispatch_config()

        # Original values must NOT survive — only resolver values
        assert dispatch_cfg.temperature != pytest.approx(1.5)
        assert dispatch_cfg.top_p != pytest.approx(0.3)
        assert dispatch_cfg.temperature == pytest.approx(_SENTINEL_TEMP)
        assert dispatch_cfg.top_p == pytest.approx(_SENTINEL_TOP_P)


# ─────────────────── Test 2: Production Clamp Propagation ────────────────────


class TestProductionClampPropagation:
    """Illegal symbolic combos must be clamped at dispatch time."""

    def test_hot_safe_narrow_clamped_at_dispatch(self) -> None:
        from services.session_turn_adapter import ProviderTurnAdapter

        pcfg = _make_pcfg(heat_level="hot_safe", top_p_level="narrow")
        adapter = ProviderTurnAdapter(
            provider_name=ProviderName.OPENAI,
            api_key=SecretStr("test"),
            model_id="gpt-5.4",
            provider_config=pcfg,
            max_output_tokens=1000,
            context_turns=5,
            stream=False,
        )

        dispatch_cfg = adapter._resolve_dispatch_config()

        # HOT_SAFE → temp 0.7; NARROW clamped → DEFAULT_OFF → top_p disabled
        assert dispatch_cfg.temperature == pytest.approx(0.7)
        assert dispatch_cfg.top_p_enabled is False

    def test_hot_safe_wide_safe_clamped_at_dispatch(self) -> None:
        from services.session_turn_adapter import ProviderTurnAdapter

        pcfg = _make_pcfg(heat_level="hot_safe", top_p_level="wide_safe")
        adapter = ProviderTurnAdapter(
            provider_name=ProviderName.OPENAI,
            api_key=SecretStr("test"),
            model_id="gpt-5.4",
            provider_config=pcfg,
            max_output_tokens=1000,
            context_turns=5,
            stream=False,
        )

        dispatch_cfg = adapter._resolve_dispatch_config()
        assert dispatch_cfg.top_p_enabled is False


# ─────────────────── Test 3: Legacy Bypass Non-Participation ─────────────────


class TestLegacyBypassNonParticipation:
    """Legacy numeric values on original config must not leak to dispatch."""

    def test_original_pcfg_not_used_for_dispatch(self) -> None:
        """Even if original pcfg has extreme values, dispatch uses resolver."""
        from services.session_turn_adapter import ProviderTurnAdapter

        # Extreme legacy values that should NEVER reach the provider
        pcfg = ProviderConfig(
            temperature=2.0,
            top_p=0.01,
            heat_level="low",
            top_p_level="default_off",
        )
        adapter = ProviderTurnAdapter(
            provider_name=ProviderName.OPENAI,
            api_key=SecretStr("test"),
            model_id="gpt-5.4",
            provider_config=pcfg,
            max_output_tokens=1000,
            context_turns=5,
            stream=False,
        )

        dispatch_cfg = adapter._resolve_dispatch_config()

        # LOW → 0.2, not 2.0; DEFAULT_OFF → top_p_enabled=False
        assert dispatch_cfg.temperature == pytest.approx(0.2)
        assert dispatch_cfg.temperature_enabled is True
        assert dispatch_cfg.top_p_enabled is False

    def test_direct_field_access_matches_resolver(self) -> None:
        """Providers read temperature/top_p directly from dispatch config (BUG-007)."""
        from services.session_turn_adapter import ProviderTurnAdapter

        pcfg = _make_pcfg(heat_level="mid", top_p_level="narrow")
        adapter = ProviderTurnAdapter(
            provider_name=ProviderName.OPENAI,
            api_key=SecretStr("test"),
            model_id="gpt-5.4",
            provider_config=pcfg,
            max_output_tokens=1000,
            context_turns=5,
            stream=False,
        )

        dispatch_cfg = adapter._resolve_dispatch_config()

        # MID → 0.5, NARROW → 0.8 — providers read these directly
        assert dispatch_cfg.temperature == pytest.approx(0.5)
        assert dispatch_cfg.temperature_enabled is True
        assert dispatch_cfg.top_p == pytest.approx(0.8)
        assert dispatch_cfg.top_p_enabled is True


# ─────────────────── Test 4: Dispatch Seam Logging ───────────────────────────


class TestDispatchSeamLogging:
    """Telemetry must include symbolic + numeric + clamp metadata."""

    def test_dispatch_logs_sampling_state(self, caplog: pytest.LogCaptureFixture) -> None:
        from services.session_turn_adapter import ProviderTurnAdapter

        pcfg = _make_pcfg(heat_level="hot_safe", top_p_level="narrow")
        adapter = ProviderTurnAdapter(
            provider_name=ProviderName.OPENAI,
            api_key=SecretStr("test"),
            model_id="gpt-5.4",
            provider_config=pcfg,
            max_output_tokens=1000,
            context_turns=5,
            stream=False,
        )

        with caplog.at_level(logging.INFO, logger="workbench"):
            adapter._resolve_dispatch_config()

        log_text = caplog.text

        # Verify all required telemetry fields are present
        assert "heat=hot_safe" in log_text
        assert "top_p_level=default_off" in log_text  # clamped from narrow
        assert "clamped=True" in log_text
        assert "hot_safe_forces_default_off_top_p" in log_text
        assert "openai" in log_text
        assert "gpt-5.4" in log_text

    def test_dispatch_logs_unclamped_state(self, caplog: pytest.LogCaptureFixture) -> None:
        from services.session_turn_adapter import ProviderTurnAdapter

        pcfg = _make_pcfg(heat_level="mid", top_p_level="narrow")
        adapter = ProviderTurnAdapter(
            provider_name=ProviderName.OPENAI,
            api_key=SecretStr("test"),
            model_id="gpt-5.4",
            provider_config=pcfg,
            max_output_tokens=1000,
            context_turns=5,
            stream=False,
        )

        with caplog.at_level(logging.INFO, logger="workbench"):
            adapter._resolve_dispatch_config()

        assert "heat=mid" in caplog.text
        assert "top_p_level=narrow" in caplog.text
        assert "clamped=False" in caplog.text


# ─────────────────── Test 5: Anti-Regression ─────────────────────────────────


class TestAntiRegression:
    """Prior sprint protections must remain intact."""

    def test_beta11_corruption_detection(self) -> None:
        from providers.openai_provider import _is_corrupted_content
        assert _is_corrupted_content("\x00" * 20 + "abc")

    def test_beta11_finish_reason_field(self) -> None:
        r = SessionTurnResult(success=True, finish_reason="stop", complete=True)
        assert r.finish_reason == "stop"

    def test_beta12_resolver_exists(self) -> None:
        r = resolve_sampling(
            provider_id="openai", model_id="gpt-5.4",
            heat_level="mid", top_p_level="default_off",
        )
        assert r.temperature == pytest.approx(0.5)

    def test_beta12_enums_exist(self) -> None:
        assert HeatLevel.HOT_SAFE == "hot_safe"
        assert TopPLevel.DEFAULT_OFF == "default_off"


# ─────────────────── Version guard ───────────────────────────────────────────


class TestBeta13Version:
    def test_app_version(self) -> None:
        assert APP_VERSION.startswith("v5.0.0b")
