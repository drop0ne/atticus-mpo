"""
tests/test_tdc1_phase2.py
─────────────────────────
TDC-1 Phase 2 acceptance tests:
  BUG-007 — Deprecated effective_temperature/effective_top_p removal
  DEBT-02 — SDK boundary annotation completeness
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from core.types import ProviderConfig

# ─────────────── BUG-007: Deprecated Helper Removal ─────────────────────────


class TestDeprecatedHelperRemoval:
    """effective_temperature() and effective_top_p() must no longer exist."""

    def test_effective_temperature_removed(self) -> None:
        """ProviderConfig must not have effective_temperature method."""
        assert not hasattr(ProviderConfig, "effective_temperature"), (
            "effective_temperature() still exists on ProviderConfig — BUG-007 not resolved"
        )

    def test_effective_top_p_removed(self) -> None:
        """ProviderConfig must not have effective_top_p method."""
        assert not hasattr(ProviderConfig, "effective_top_p"), (
            "effective_top_p() still exists on ProviderConfig — BUG-007 not resolved"
        )

    def test_no_callable_references_in_source(self) -> None:
        """No source file should call the deprecated methods."""
        root = Path(__file__).resolve().parents[1]
        violations = []
        for py_file in root.rglob("*.py"):
            if any(p in py_file.parts for p in ("tests", "__pycache__", ".venv", "venv")):
                continue
            src = py_file.read_text(encoding="utf-8")
            # Look for actual method calls, not docstring/comment references
            for i, line in enumerate(src.splitlines(), 1):
                stripped = line.lstrip()
                if stripped.startswith(("#", '"""', "'")):
                    continue
                if ".effective_temperature()" in line or ".effective_top_p()" in line:
                    violations.append(f"{py_file.name}:{i}")
        assert not violations, f"Deprecated helper calls found: {violations}"


class TestDirectFieldAccessPattern:
    """Providers must read sampling values directly from ProviderConfig fields."""

    def test_providers_use_direct_field_access(self) -> None:
        """All provider _sampling_kwargs must use config.temperature, not deprecated helpers."""
        root = Path(__file__).resolve().parents[1]
        for provider_file in ["providers/anthropic_provider.py",
                               "providers/openai_provider.py",
                               "providers/gemini_provider.py"]:
            src = (root / provider_file).read_text(encoding="utf-8")
            assert ".effective_temperature()" not in src, f"{provider_file} still calls effective_temperature()"
            assert ".effective_top_p()" not in src, f"{provider_file} still calls effective_top_p()"

    def test_dispatch_config_carries_enabled_flags(self) -> None:
        """_resolve_dispatch_config must set temperature_enabled and top_p_enabled."""
        from unittest.mock import patch

        from core.types import ProviderName, SecretStr
        from services.sampling_resolver import HeatLevel, ResolvedSampling, TopPLevel
        from services.session_turn_adapter import ProviderTurnAdapter

        resolved = ResolvedSampling(
            temperature=0.5, top_p=0.8,
            heat_level=HeatLevel.MID, top_p_level=TopPLevel.NARROW,
            clamped=False, clamp_reason=None,
        )
        pcfg = ProviderConfig(heat_level="mid", top_p_level="narrow")
        adapter = ProviderTurnAdapter(
            provider_name=ProviderName.OPENAI,
            api_key=SecretStr("test"),
            model_id="gpt-5.4",
            provider_config=pcfg,
            max_output_tokens=1000,
            context_turns=5,
            stream=False,
        )
        with patch("services.session_turn_adapter.resolve_sampling", return_value=resolved):
            cfg = adapter._resolve_dispatch_config()

        assert cfg.temperature_enabled is True
        assert cfg.top_p_enabled is True
        assert cfg.temperature == pytest.approx(0.5)
        assert cfg.top_p == pytest.approx(0.8)

    def test_dispatch_config_disabled_when_none(self) -> None:
        """When resolver returns None for top_p, top_p_enabled must be False."""
        from unittest.mock import patch

        from core.types import ProviderName, SecretStr
        from services.sampling_resolver import HeatLevel, ResolvedSampling, TopPLevel
        from services.session_turn_adapter import ProviderTurnAdapter

        resolved = ResolvedSampling(
            temperature=0.2, top_p=None,
            heat_level=HeatLevel.LOW, top_p_level=TopPLevel.DEFAULT_OFF,
            clamped=False, clamp_reason=None,
        )
        pcfg = ProviderConfig(heat_level="low", top_p_level="default_off")
        adapter = ProviderTurnAdapter(
            provider_name=ProviderName.OPENAI,
            api_key=SecretStr("test"),
            model_id="gpt-5.4",
            provider_config=pcfg,
            max_output_tokens=1000,
            context_turns=5,
            stream=False,
        )
        with patch("services.session_turn_adapter.resolve_sampling", return_value=resolved):
            cfg = adapter._resolve_dispatch_config()

        assert cfg.temperature_enabled is True
        assert cfg.top_p_enabled is False


# ─────────────── DEBT-02: Full Annotation Completeness ──────────────────────


class TestDebt02FullAnnotation:
    """All broad catches in source must carry boundary annotations."""

    def test_all_broad_catches_annotated(self) -> None:
        """Every except Exception in source must have a boundary classification."""
        root = Path(__file__).resolve().parents[1]
        unannotated = []
        annotation_patterns = re.compile(
            r"DEBT-02|SDK boundary|must not crash|must never raise|must remain broad|"
            r"ctypes.*boundary|keyring SDK|pragma: no cover|Tkinter clipboard|"
            r"callback boundary|safety.net|handler boundary|thread.death|TTS backend|"
            r"TTS SDK|CodeRunner|deprecated engine|catalog discovery|"
            r"distillation|turn execution|stream finalization|cleanup must not"
        )
        for py_file in root.rglob("*.py"):
            if any(p in py_file.parts for p in ("tests", "__pycache__", ".venv", "venv")):
                continue
            for i, line in enumerate(py_file.read_text(encoding="utf-8").splitlines(), 1):
                if "except Exception" in line and not annotation_patterns.search(line):
                    unannotated.append(f"{py_file.name}:{i}: {line.strip()}")
        assert not unannotated, (
            "Unannotated broad catches found:\n" + "\n".join(unannotated)
        )
