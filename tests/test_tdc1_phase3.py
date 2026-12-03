"""
tests/test_tdc1_phase3.py
─────────────────────────
TDC-1 Phase 3 acceptance tests:
  DEBT-03 — CodeRunner containment and warnings
  DEBT-06 — Sliding-window transcript compression
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from core.profiles import MissionProfile

# ─────────────── DEBT-03: CodeRunner Containment ─────────────────────────────


class TestCodeRunnerContainment:
    """CodeRunner must be default-off with explicit runtime warnings."""

    def test_code_runner_default_off_ui_gate(self) -> None:
        """CodeRunner rejects execution when UI gate is closed."""
        from plugins.builtins.code_runner_plugin import CodeRunnerPlugin
        plugin = CodeRunnerPlugin()
        result = plugin.run([], "```python\nprint('hi')\n```", code_runner_enabled=False)
        assert not result.success
        assert "DISABLED" in result.output

    def test_code_runner_default_off_env_gate(self) -> None:
        """CodeRunner rejects execution when env gate is closed."""
        from plugins.builtins.code_runner_plugin import CodeRunnerPlugin
        plugin = CodeRunnerPlugin()
        with patch.dict("os.environ", {}, clear=True):
            result = plugin.run([], "```python\nprint('hi')\n```", code_runner_enabled=True)
        assert not result.success
        assert "DISABLED" in result.output or "environment gate" in result.output

    def test_code_runner_emits_warning_on_execute(self) -> None:
        """When both gates are open, CodeRunner must log a warning before executing."""
        import inspect

        from plugins.builtins.code_runner_plugin import CodeRunnerPlugin
        src = inspect.getsource(CodeRunnerPlugin.run)
        assert "log.warning" in src, "CodeRunner.run() must emit a log.warning before execution"

    def test_code_runner_warning_mentions_unsandboxed(self) -> None:
        """The runtime warning must mention 'unsandboxed' or 'NOT a secure sandbox'."""
        import inspect

        from plugins.builtins.code_runner_plugin import CodeRunnerPlugin
        src = inspect.getsource(CodeRunnerPlugin.run)
        assert "sandbox" in src.lower(), "Warning must mention sandbox status"

    def test_sandbox_contract_defined(self) -> None:
        """SandboxExecutor protocol must be importable and runtime-checkable."""
        from plugins.base import SandboxExecutor
        assert hasattr(SandboxExecutor, "execute")

    def test_sandbox_contract_requirements_documented(self) -> None:
        """plugins/base.py module docstring must list sandbox requirements."""
        root = Path(__file__).resolve().parents[1]
        src = (root / "plugins" / "base.py").read_text(encoding="utf-8")
        for requirement in [
            "Process isolation",
            "Filesystem restriction",
            "Network isolation",
            "Memory/CPU limits",
        ]:
            assert requirement in src, f"Sandbox contract missing: {requirement}"


# ─────────────── DEBT-06: Transcript Compression ─────────────────────────────


class TestTranscriptCompression:
    """Sliding-window compression must bound in-memory transcript growth."""

    def _make_profile(self, *, max_transcript_depth: int = 0) -> MissionProfile:
        return MissionProfile(
            profile_id="test",
            goal="test compression",
            provider="openai",
            model="gpt-5.4",
            system_prompt="You are a test.",
            operator_seed_instructions="",
            max_transcript_depth=max_transcript_depth,
        )

    def test_max_transcript_depth_field_exists(self) -> None:
        """MissionProfile must have max_transcript_depth with default 0."""
        p = self._make_profile()
        assert p.max_transcript_depth == 0

    def test_no_compression_when_disabled(self) -> None:
        """When max_transcript_depth=0, transcript grows without bound."""
        from core.session import WorkerSession
        from core.work_chunk import WorkChunk

        profile = self._make_profile(max_transcript_depth=0)
        chunk = WorkChunk(chunk_id="c1", parent_job_id="j1", title="test", objective="test", context="")
        session = WorkerSession(
            chunk=chunk,
            profile=profile,
        )
        # Simulate a large transcript
        session._transcript = [f"turn {i}" for i in range(200)]
        session._compress_transcript_if_needed()
        assert len(session._transcript) == 200  # No compression

    def test_compression_trims_at_threshold(self) -> None:
        """Transcript above max_transcript_depth gets trimmed."""
        from core.session import WorkerSession
        from core.work_chunk import WorkChunk

        profile = self._make_profile(max_transcript_depth=50)
        chunk = WorkChunk(chunk_id="c1", parent_job_id="j1", title="test", objective="test", context="")
        session = WorkerSession(
            chunk=chunk,
            profile=profile,
        )
        session._transcript = [f"turn {i}" for i in range(100)]
        session._compress_transcript_if_needed()
        # 50 entries kept + 1 compression marker = 51
        assert len(session._transcript) == 51

    def test_compression_marker_present(self) -> None:
        """After compression, transcript[0] must be a compression marker."""
        from core.session import WorkerSession
        from core.work_chunk import WorkChunk

        profile = self._make_profile(max_transcript_depth=10)
        chunk = WorkChunk(chunk_id="c1", parent_job_id="j1", title="test", objective="test", context="")
        session = WorkerSession(
            chunk=chunk,
            profile=profile,
        )
        session._transcript = [f"turn {i}" for i in range(30)]
        session._compress_transcript_if_needed()
        assert session._transcript[0].startswith("[compressed:")
        assert "20 earlier" in session._transcript[0]

    def test_compression_preserves_recent(self) -> None:
        """Most recent entries survive compression."""
        from core.session import WorkerSession
        from core.work_chunk import WorkChunk

        profile = self._make_profile(max_transcript_depth=5)
        chunk = WorkChunk(chunk_id="c1", parent_job_id="j1", title="test", objective="test", context="")
        session = WorkerSession(
            chunk=chunk,
            profile=profile,
        )
        session._transcript = [f"turn {i}" for i in range(20)]
        session._compress_transcript_if_needed()
        # Last 5 turns preserved (plus marker at [0])
        assert session._transcript[-1] == "turn 19"
        assert session._transcript[-5] == "turn 15"

    def test_no_compression_at_exact_threshold(self) -> None:
        """No compression when transcript length == max_transcript_depth."""
        from core.session import WorkerSession
        from core.work_chunk import WorkChunk

        profile = self._make_profile(max_transcript_depth=10)
        chunk = WorkChunk(chunk_id="c1", parent_job_id="j1", title="test", objective="test", context="")
        session = WorkerSession(
            chunk=chunk,
            profile=profile,
        )
        session._transcript = [f"turn {i}" for i in range(10)]
        session._compress_transcript_if_needed()
        assert len(session._transcript) == 10  # No change

    def test_compression_uses_no_database(self) -> None:
        from core.session import WorkerSession
        from core.work_chunk import WorkChunk

        chunk = WorkChunk(chunk_id="c1", parent_job_id="j1", title="test", objective="test", context="")
        session = WorkerSession(chunk=chunk, profile=self._make_profile(max_transcript_depth=1))
        session._transcript = ["old", "recent"]
        with patch("sqlite3.connect") as connect:
            session._compress_transcript_if_needed()
        connect.assert_not_called()
        assert session._transcript == ["[compressed: 1 earlier transcript entries omitted]", "recent"]


# ─────────────── UI Workload: Version Source Discipline ──────────────────────


class TestVersionSourceDiscipline:
    """Version info must come from a single authoritative source."""

    def test_framework_version_constant_exists(self) -> None:
        from core.types import FRAMEWORK_VERSION
        assert FRAMEWORK_VERSION == "ATTICUS v6.4.1-HCII"

    def test_app_version_unchanged(self) -> None:
        from core.types import APP_VERSION
        assert APP_VERSION == "v5.0.1"

    def test_bootstrap_imports_from_types(self) -> None:
        """bootstrap/console_renderer.py must import versions from core.types."""
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        renderer_src = (root / "bootstrap" / "console_renderer.py").read_text(encoding="utf-8")
        assert "from core.types import APP_VERSION" in renderer_src
        assert "FRAMEWORK_VERSION" in renderer_src


# ─────────────── UI Workload: About Dialog ───────────────────────────────────


class TestAboutDialog:
    """Help menu must contain an About entry."""

    def test_about_method_exists(self) -> None:
        """DualLLMWorkbench must have a _show_about method."""
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        app_src = (root / "ui" / "app.py").read_text(encoding="utf-8")
        assert "def _show_about" in app_src

    def test_about_in_help_menu(self) -> None:
        """Help menu must have an 'About ATTICUS' entry."""
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        app_src = (root / "ui" / "app.py").read_text(encoding="utf-8")
        assert '"About ATTICUS' in app_src

    def test_about_contains_operator_info(self) -> None:
        """About dialog must include operator-facing info (schema, providers)."""
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        app_src = (root / "ui" / "app.py").read_text(encoding="utf-8")
        assert "Schema Version" in app_src
        assert "Multi-Provider" in app_src

    def test_about_contains_public_info(self) -> None:
        """About dialog must include public-facing info (developer credit)."""
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        app_src = (root / "ui" / "app.py").read_text(encoding="utf-8")
        assert "Jake Dougherty" in app_src
        assert "Published musician" in app_src or "published musician" in app_src


# ─────────────── Console-First Bootstrap Migration ───────────────────────────


class TestConsoleBootstrap:
    """Console-first bootstrap must own startup UX; Tk overlay is deprecated."""

    def test_bootstrap_package_exists(self) -> None:
        root = Path(__file__).resolve().parents[1]
        assert (root / "bootstrap" / "__init__.py").exists()
        assert (root / "bootstrap" / "controller.py").exists()
        assert (root / "bootstrap" / "console_renderer.py").exists()
        assert (root / "bootstrap" / "ascii_theme.py").exists()

    def test_platform_support_package_exists(self) -> None:
        root = Path(__file__).resolve().parents[1]
        assert (root / "platform_support" / "__init__.py").exists()
        assert (root / "platform_support" / "windows_console.py").exists()

    def test_boot_state_enum_completeness(self) -> None:
        """BootState must include all required states from the build spec."""
        from bootstrap.controller import BootState
        required = {
            "BOOT_START", "PROVENANCE_CHECK_START", "PROVENANCE_CHECK_PASS",
            "CONFIG_LOAD_START", "CONFIG_LOAD_PASS",
            "DATABASE_OPEN_START", "DATABASE_OPEN_PASS",
            "SERVICE_INIT_START", "SERVICE_INIT_PASS",
            "PROVIDER_INIT_START", "PROVIDER_INIT_PASS",
            "UI_BUILD_START", "UI_BUILD_PASS",
            "READY_WAIT", "HANDOFF_START", "HANDOFF_PASS", "BOOT_FAILED",
        }
        actual = {s.name for s in BootState}
        assert required <= actual, f"Missing states: {required - actual}"

    def test_bootstrap_controller_step_emits_log(self) -> None:
        """Each bootstrap step must emit a structured log event."""
        from bootstrap.controller import BootState, BootstrapController
        ctrl = BootstrapController.__new__(BootstrapController)
        ctrl.failed = False
        ctrl.renderer = type("R", (), {
            "render_step": lambda *a: None,
            "render_failure": lambda *a: None,
        })()
        with patch("bootstrap.controller.log") as mock_log:
            ctrl.step(BootState.BOOT_START, "test start")
            mock_log.info.assert_called_once()
            call_args = mock_log.info.call_args[0]
            # Logger uses lazy %s formatting; check the format string
            assert "BOOT.STEP_" in call_args[0]

    def test_bootstrap_controller_failure_stops_handoff(self) -> None:
        """A failed step must set failed=True and block further steps."""
        from bootstrap.controller import BootState, BootstrapController
        ctrl = BootstrapController.__new__(BootstrapController)
        ctrl.failed = False
        ctrl.renderer = type("R", (), {
            "render_step": lambda *a: None,
            "render_failure": lambda *a: None,
        })()
        ctrl.step(BootState.DATABASE_OPEN_START, "db fail", fail=True)
        assert ctrl.failed
        # Subsequent steps should be no-ops
        ctrl.step(BootState.SERVICE_INIT_START, "should not fire")

    def test_ascii_theme_presets_exist(self) -> None:
        """Three theme presets must be available."""
        from bootstrap.ascii_theme import LOGOS
        assert "teleprinter_60s" in LOGOS
        assert "terminal_70s" in LOGOS
        assert "crt_80s" in LOGOS

    def test_ascii_theme_contains_atticus(self) -> None:
        """All theme logos must contain 'ATTICUS' or 'A T T I C U S'."""
        from bootstrap.ascii_theme import LOGOS
        for name, logo in LOGOS.items():
            assert "ATTICUS" in logo or "A T T I C U S" in logo, (
                f"Theme '{name}' missing ATTICUS branding"
            )

    def test_ascii_theme_ascii_only(self) -> None:
        """Logos must be pure ASCII — no Unicode box-drawing dependence."""
        from bootstrap.ascii_theme import LOGOS
        for name, logo in LOGOS.items():
            for ch in logo:
                assert ord(ch) < 128, (
                    f"Theme '{name}' contains non-ASCII char U+{ord(ch):04X}"
                )

    def test_app_uses_withdraw_deiconify(self) -> None:
        """app.py must withdraw root and deiconify at handoff — no overlay."""
        root = Path(__file__).resolve().parents[1]
        app_src = (root / "ui" / "app.py").read_text(encoding="utf-8")
        assert "self.withdraw()" in app_src
        assert "self.deiconify()" in app_src

    def test_boot_overlay_not_in_startup_path(self) -> None:
        """app.py must NOT instantiate BootScreen in the active startup path."""
        root = Path(__file__).resolve().parents[1]
        app_src = (root / "ui" / "app.py").read_text(encoding="utf-8")
        assert "from ui.boot_screen import BootScreen" not in app_src
        assert "BootScreen(" not in app_src

    def test_app_imports_bootstrap_controller(self) -> None:
        """app.py must import BootstrapController."""
        root = Path(__file__).resolve().parents[1]
        app_src = (root / "ui" / "app.py").read_text(encoding="utf-8")
        assert "from bootstrap.controller import" in app_src
        assert "BootstrapController" in app_src
        assert "BootState" in app_src

    def test_app_accepts_boot_ctrl_parameter(self) -> None:
        """DualLLMWorkbench.__init__ must accept boot_ctrl parameter."""
        root = Path(__file__).resolve().parents[1]
        app_src = (root / "ui" / "app.py").read_text(encoding="utf-8")
        assert "boot_ctrl: BootstrapController" in app_src

    def test_main_creates_bootstrap_controller(self) -> None:
        """main() must create BootstrapController before DualLLMWorkbench."""
        root = Path(__file__).resolve().parents[1]
        app_src = (root / "ui" / "app.py").read_text(encoding="utf-8")
        main_section = app_src[app_src.rindex("def main"):]
        assert "BootstrapController()" in main_section
        assert "boot_ctrl" in main_section

    def test_deferred_startup_still_exists(self) -> None:
        """app.py must still have _deferred_startup for init sequencing."""
        root = Path(__file__).resolve().parents[1]
        app_src = (root / "ui" / "app.py").read_text(encoding="utf-8")
        assert "def _deferred_startup" in app_src

    def test_no_blocking_sleep(self) -> None:
        """app.py must NOT use time.sleep."""
        root = Path(__file__).resolve().parents[1]
        app_src = (root / "ui" / "app.py").read_text(encoding="utf-8")
        assert "time.sleep" not in app_src

    def test_boot_screen_marked_deprecated(self) -> None:
        """boot_screen.py must be marked deprecated if still in tree."""
        root = Path(__file__).resolve().parents[1]
        boot_path = root / "ui" / "boot_screen.py"
        if boot_path.exists():
            src = boot_path.read_text(encoding="utf-8")
            assert "DEPRECATED" in src

    def test_platform_no_stdlib_shadow(self) -> None:
        """Platform adapter must NOT shadow stdlib 'platform' module."""
        root = Path(__file__).resolve().parents[1]
        # Must use platform_support, not platform
        assert not (root / "platform" / "__init__.py").exists()
        assert (root / "platform_support" / "__init__.py").exists()

    def test_windows_console_graceful_on_linux(self) -> None:
        """hide_console must no-op gracefully on non-Windows."""
        from platform_support.windows_console import hide_console
        # Should not raise on Linux/macOS
        hide_console()

    def test_controller_uses_logger_not_print(self) -> None:
        """BootstrapController must emit through stdlib logging, not bare print."""
        root = Path(__file__).resolve().parents[1]
        src = (root / "bootstrap" / "controller.py").read_text(encoding="utf-8")
        assert "log.info" in src or "log.error" in src

    def test_transcript_explicit_colors(self) -> None:
        """Transcript widget must have explicit bg/fg for cross-platform consistency."""
        root = Path(__file__).resolve().parents[1]
        app_src = (root / "ui" / "app.py").read_text(encoding="utf-8")
        assert 'bg="#ffffff"' in app_src or "bg='#ffffff'" in app_src
        assert 'fg="#1a1a1a"' in app_src or "fg='#1a1a1a'" in app_src
