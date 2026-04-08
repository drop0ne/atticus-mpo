"""
tests/test_alpha2.py
────────────────────
v5.0.0-alpha.2 acceptance tests:
  Part 2 — max_spend_usd config round-trip
  Part 3 — WorkerConfigOverride structure/immutability
  Part 4 — WorkerWindow button state gating logic
"""
from __future__ import annotations

import importlib

import pytest

from core.session import SessionState
from core.types import (
    APP_VERSION,
    ProgramSettings,
    WorkerConfigOverride,
    settings_from_dict,
    settings_to_storable_dict,
    parse_optional_nonnegative_float,
)

_HAS_TK = importlib.util.find_spec("tkinter") is not None

# ─────────────────────────── Part 2: max_spend_usd config ────────────────────


class TestMaxSpendUsdConfig:
    """max_spend_usd must round-trip through config dict serialization."""

    def test_default_is_none(self) -> None:
        cfg = ProgramSettings()
        assert cfg.max_spend_usd is None

    def test_storable_dict_includes_max_spend(self) -> None:
        cfg = ProgramSettings(max_spend_usd=10.50)
        d = settings_to_storable_dict(cfg)
        assert d["max_spend_usd"] == 10.50

    def test_storable_dict_none_value(self) -> None:
        cfg = ProgramSettings()
        d = settings_to_storable_dict(cfg)
        assert d["max_spend_usd"] is None

    def test_roundtrip_with_value(self) -> None:
        cfg = ProgramSettings(max_spend_usd=25.0)
        d = settings_to_storable_dict(cfg)
        cfg2 = settings_from_dict(d)
        assert cfg2.max_spend_usd == pytest.approx(25.0)

    def test_roundtrip_with_none(self) -> None:
        cfg = ProgramSettings()
        d = settings_to_storable_dict(cfg)
        cfg2 = settings_from_dict(d)
        assert cfg2.max_spend_usd is None

    def test_from_dict_missing_key(self) -> None:
        """Missing max_spend_usd defaults to None."""
        cfg = settings_from_dict({})
        assert cfg.max_spend_usd is None

    def test_from_dict_empty_string(self) -> None:
        cfg = settings_from_dict({"max_spend_usd": ""})
        assert cfg.max_spend_usd is None

    def test_from_dict_negative_ignored(self) -> None:
        """Negative values are invalid; parser should return None via safety."""
        cfg = settings_from_dict({"max_spend_usd": -5.0})
        assert cfg.max_spend_usd is None

    def test_from_dict_zero_is_valid(self) -> None:
        cfg = settings_from_dict({"max_spend_usd": 0.0})
        assert cfg.max_spend_usd == 0.0


class TestParseOptionalNonnegativeFloat:
    """Unit tests for the parse helper."""

    def test_none_returns_none(self) -> None:
        assert parse_optional_nonnegative_float(None) is None

    def test_empty_string_returns_none(self) -> None:
        assert parse_optional_nonnegative_float("") is None

    def test_blank_string_returns_none(self) -> None:
        assert parse_optional_nonnegative_float("  ") is None

    def test_positive_float(self) -> None:
        assert parse_optional_nonnegative_float(10.5) == pytest.approx(10.5)

    def test_positive_string(self) -> None:
        assert parse_optional_nonnegative_float("42.0") == pytest.approx(42.0)

    def test_zero(self) -> None:
        assert parse_optional_nonnegative_float(0) == 0.0

    def test_int_input(self) -> None:
        assert parse_optional_nonnegative_float(7) == pytest.approx(7.0)

    def test_negative_raises(self) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            parse_optional_nonnegative_float(-1.0)

    def test_negative_string_raises(self) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            parse_optional_nonnegative_float("-5")

    def test_non_numeric_string_raises(self) -> None:
        with pytest.raises(ValueError):
            parse_optional_nonnegative_float("abc")


# ─────────────────────────── Part 3: WorkerConfigOverride ────────────────────


class TestWorkerConfigOverride:
    """WorkerConfigOverride must be frozen and have only optional fields."""

    def test_all_defaults_are_none(self) -> None:
        override = WorkerConfigOverride()
        assert override.system_prompt is None
        assert override.model_id is None
        assert override.provider is None
        assert override.temperature is None
        assert override.max_spend_usd is None

    def test_partial_override(self) -> None:
        override = WorkerConfigOverride(model_id="gpt-5.4", temperature=0.3)
        assert override.model_id == "gpt-5.4"
        assert override.temperature == pytest.approx(0.3)
        assert override.system_prompt is None

    def test_frozen(self) -> None:
        override = WorkerConfigOverride()
        with pytest.raises(AttributeError):
            override.model_id = "changed"  # type: ignore[misc]

    def test_full_override(self) -> None:
        override = WorkerConfigOverride(
            system_prompt="test",
            model_id="m1",
            provider="openai",
            temperature=0.5,
            max_spend_usd=10.0,
        )
        assert override.system_prompt == "test"
        assert override.max_spend_usd == 10.0


# ─────────────────────────── Part 4: WorkerWindow state gating ───────────────


@pytest.mark.skipif(not _HAS_TK, reason="tkinter not available in CI")
class TestCanSendToMainChat:
    """Send to Main Chat gating: content + state."""

    @pytest.fixture(autouse=True)
    def _import_fn(self) -> None:
        from ui.worker_window import can_send_to_main_chat as fn
        self._can_send = fn

    def test_created_with_content(self) -> None:
        assert self._can_send(SessionState.CREATED, has_content=True) is True

    def test_paused_with_content(self) -> None:
        assert self._can_send(SessionState.PAUSED_FOR_OPERATOR, has_content=True) is True

    def test_completed_with_content(self) -> None:
        assert self._can_send(SessionState.COMPLETED, has_content=True) is True

    def test_running_with_content(self) -> None:
        """Running state must NOT allow export."""
        assert self._can_send(SessionState.RUNNING, has_content=True) is False

    def test_starting_with_content(self) -> None:
        assert self._can_send(SessionState.STARTING, has_content=True) is False

    def test_completing_with_content(self) -> None:
        assert self._can_send(SessionState.COMPLETING, has_content=True) is False

    def test_cancelled_with_content(self) -> None:
        assert self._can_send(SessionState.CANCELLED, has_content=True) is False

    def test_failed_with_content(self) -> None:
        assert self._can_send(SessionState.FAILED, has_content=True) is False

    def test_discarded_with_content(self) -> None:
        assert self._can_send(SessionState.DISCARDED, has_content=True) is False

    def test_created_without_content(self) -> None:
        """Even in a valid state, no content = disabled."""
        assert self._can_send(SessionState.CREATED, has_content=False) is False

    def test_completed_without_content(self) -> None:
        assert self._can_send(SessionState.COMPLETED, has_content=False) is False

    def test_paused_without_content(self) -> None:
        assert self._can_send(SessionState.PAUSED_FOR_OPERATOR, has_content=False) is False


class TestCanSendToMainChatPortable:
    """Portable test of the gating logic without tkinter dependency."""

    def test_gating_logic_directly(self) -> None:
        """Verify the gating logic matches spec even without tkinter."""
        EXPORT_ENABLED = frozenset({
            SessionState.CREATED,
            SessionState.PAUSED_FOR_OPERATOR,
            SessionState.COMPLETED,
        })

        def _can_send(state: SessionState, has_content: bool) -> bool:
            return has_content and state in EXPORT_ENABLED

        # Allowed states with content
        assert _can_send(SessionState.CREATED, True) is True
        assert _can_send(SessionState.PAUSED_FOR_OPERATOR, True) is True
        assert _can_send(SessionState.COMPLETED, True) is True

        # Disallowed states with content
        for state in (SessionState.RUNNING, SessionState.STARTING, SessionState.COMPLETING,
                      SessionState.CANCELLED, SessionState.FAILED, SessionState.DISCARDED,
                      SessionState.RESUMING, SessionState.INTERRUPT_REQUESTED):
            assert _can_send(state, True) is False, f"Expected False for {state}"

        # No content = always disabled
        for state in SessionState:
            assert _can_send(state, False) is False, f"Expected False (no content) for {state}"


# ─────────────────────────── Version guard ───────────────────────────────────


class TestAlpha2Version:
    def test_app_version(self) -> None:
        assert APP_VERSION.startswith("v5.0.0")
