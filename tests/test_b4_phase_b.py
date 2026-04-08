"""
tests/test_b4_phase_b.py
Sprint B4 Phase B -- UX polish, catalog truth, theme, DoD overlay tests.
"""
from __future__ import annotations
from core.types import ProviderName


class TestOllamaCatalogTruth:
    def test_ollama_catalog_empty(self) -> None:
        from providers.model_catalog import _OLLAMA_CATALOG
        assert len(_OLLAMA_CATALOG) == 0

    def test_ollama_fallback_returns_empty(self) -> None:
        from providers.model_catalog import ModelCatalogService
        svc = ModelCatalogService()
        result = svc.get_fallback_models(ProviderName.OLLAMA)
        assert len(result.models) == 0


class TestSettingsSizing:
    def test_no_hardcoded_950(self) -> None:
        with open("ui/settings_dialog.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "max(self.winfo_reqwidth(), 950)" not in src
        assert "max(self.winfo_reqheight(), 750)" not in src

    def test_preferred_dialog_sizing(self) -> None:
        with open("ui/settings_dialog.py", "r", encoding="utf-8") as f:
            src = f.read()
        # B4.1: upgraded to 1280x900 preferred, 900x650 min
        assert "1280" in src
        assert "900" in src

    def test_combo_sticky_w(self) -> None:
        with open("ui/settings_dialog.py", "r", encoding="utf-8") as f:
            src = f.read()
        # Model combobox grid should NOT use sticky="ew"
        # (sampling combos may still have ew, but model combos should be w)
        assert "sticky=" + chr(34) + "w" + chr(34) in src  # model combobox uses w not ew


class TestCoastalBluesTheme:
    def test_theme_method_exists(self) -> None:
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "def _apply_coastal_theme" in src

    def test_theme_before_build_ui(self) -> None:
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        theme_pos = src.index("_apply_coastal_theme()")
        build_pos = src.index("self._build_ui()")
        assert theme_pos < build_pos

    def test_clam_theme_baseline(self) -> None:
        """B4.1 Corrective: theme_use('clam') must be in _apply_coastal_theme."""
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert 'theme_use("clam")' in src

    def test_uses_palette_colors(self) -> None:
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        # B4.1: updated palette — dark accent + inverted active tabs
        for color in ["#012A4A", "#014F86", "#468FAF", "#C5D9E8", "#E1EEF5"]:
            assert color in src, f"Missing palette color {color}"


class TestDoDOverlay:
    def test_overlay_method_exists(self) -> None:
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "def _open_dod_overlay" in src

    def test_overlay_uses_grab_set(self) -> None:
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "grab_set" in src

    def test_control_plane_targets_dod(self) -> None:
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "command=self._open_dod_overlay" in src

    def test_no_stream_coordinator(self) -> None:
        with open("ui/app.py", "r", encoding="utf-8") as f:
            src = f.read()
        assert "class StreamCoordinator" not in src
        assert "class ProviderStreamAdapter" not in src
        assert "class TranscriptPresenter" not in src

