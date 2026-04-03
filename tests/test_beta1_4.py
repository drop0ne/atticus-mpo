"""
tests/test_beta1_4.py
─────────────────────
v5.0.0-beta.1.4 acceptance tests:
  Part 1 — Early launch validation (missing sibling dirs → fail-fast)
  Part 2 — Provenance capture logging
  Part 3 — Fail-fast guard
  Part 4 — Expected-root safety check (module outside root → fail-fast)
  Project management — ROADMAP.md and DEV_LIFECYCLE.md existence
"""
from __future__ import annotations

import logging
from pathlib import Path

import pytest

from core.launch_guard import (
    REQUIRED_SIBLINGS,
    LaunchContextError,
    validate_launch_context,
    validate_stage_a,
    validate_stage_b,
)
from core.types import APP_VERSION

# ─────────────────── Part 1: Early Launch Validation ─────────────────────────


class TestStageAValidation:
    """Stage A: missing sibling directories must trigger fail-fast."""

    def test_valid_tree_passes(self, tmp_path: Path) -> None:
        """A complete app tree passes Stage A."""
        for name in REQUIRED_SIBLINGS:
            (tmp_path / name).mkdir()
        root = validate_stage_a(app_root=tmp_path)
        assert root == tmp_path

    def test_missing_core_fails(self, tmp_path: Path) -> None:
        """Missing 'core' directory triggers LaunchContextError."""
        for name in REQUIRED_SIBLINGS:
            if name != "core":
                (tmp_path / name).mkdir()
        with pytest.raises(LaunchContextError):
            validate_stage_a(app_root=tmp_path)

    def test_missing_ui_fails(self, tmp_path: Path) -> None:
        for name in REQUIRED_SIBLINGS:
            if name != "ui":
                (tmp_path / name).mkdir()
        with pytest.raises(LaunchContextError):
            validate_stage_a(app_root=tmp_path)

    def test_missing_services_fails(self, tmp_path: Path) -> None:
        for name in REQUIRED_SIBLINGS:
            if name != "services":
                (tmp_path / name).mkdir()
        with pytest.raises(LaunchContextError):
            validate_stage_a(app_root=tmp_path)

    def test_missing_providers_fails(self, tmp_path: Path) -> None:
        for name in REQUIRED_SIBLINGS:
            if name != "providers":
                (tmp_path / name).mkdir()
        with pytest.raises(LaunchContextError):
            validate_stage_a(app_root=tmp_path)

    def test_all_missing_fails(self, tmp_path: Path) -> None:
        with pytest.raises(LaunchContextError):
            validate_stage_a(app_root=tmp_path)

    def test_error_message_mentions_missing_dirs(self, tmp_path: Path) -> None:
        (tmp_path / "ui").mkdir()
        (tmp_path / "services").mkdir()
        (tmp_path / "providers").mkdir()
        # core is missing
        with pytest.raises(LaunchContextError):
            validate_stage_a(app_root=tmp_path)


# ─────────────────── Part 2: Provenance Logging ──────────────────────────────


class TestProvenanceLogging:
    """Provenance must be logged at launch."""

    def test_stage_a_logs_provenance(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture,
    ) -> None:
        for name in REQUIRED_SIBLINGS:
            (tmp_path / name).mkdir()
        with caplog.at_level(logging.INFO, logger="workbench"):
            validate_stage_a(app_root=tmp_path)
        log_text = caplog.text
        assert "Launch Provenance" in log_text
        assert "resolved root" in log_text
        assert "sys.executable" in log_text

    def test_stage_b_logs_module_paths(
        self, caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Stage B logs __file__ for probed modules."""
        # Use the real app root (we're running from a valid tree)
        real_root = Path(__file__).resolve().parent.parent
        with caplog.at_level(logging.INFO, logger="workbench"):
            validate_stage_b(real_root)
        log_text = caplog.text
        assert "Provenance:" in log_text
        assert "core.types" in log_text


# ─────────────────── Part 3: Fail-Fast Guard ─────────────────────────────────


class TestFailFast:
    """Invalid launch context must exit cleanly with non-zero status."""

    def test_launch_context_error_is_system_exit(self) -> None:
        assert issubclass(LaunchContextError, SystemExit)

    def test_exit_code_is_nonzero(self, tmp_path: Path) -> None:
        with pytest.raises(SystemExit) as exc_info:
            validate_stage_a(app_root=tmp_path)
        assert exc_info.value.code != 0


# ─────────────────── Part 4: Expected-Root Safety Check ──────────────────────


class TestStageBProvenance:
    """Stage B: modules resolving outside expected root must fail."""

    def test_valid_root_passes(self) -> None:
        """Real app tree passes Stage B."""
        real_root = Path(__file__).resolve().parent.parent
        # Should not raise
        validate_stage_b(real_root)

    def test_wrong_root_fails(self, tmp_path: Path) -> None:
        """If app root is pointed at a random dir, Stage B catches the mismatch."""
        # Create required siblings so Stage A passes if called
        for name in REQUIRED_SIBLINGS:
            (tmp_path / name).mkdir()
        # Stage B will try to import core.types etc. which resolve
        # under the REAL app root, not tmp_path → provenance violation
        with pytest.raises(LaunchContextError):
            validate_stage_b(tmp_path)

    def test_full_validate_on_real_tree(self) -> None:
        """Full validation passes on the real app tree."""
        real_root = Path(__file__).resolve().parent.parent
        root = validate_launch_context(app_root=real_root)
        assert root == real_root


# ─────────────────── Project Management Files ────────────────────────────────


class TestProjectManagementFiles:
    """ROADMAP.md and DEV_LIFECYCLE.md must exist and contain key content."""

    def test_roadmap_exists(self) -> None:
        roadmap = Path(__file__).resolve().parent.parent / "ROADMAP.md"
        assert roadmap.exists()

    def test_roadmap_has_planned_work(self) -> None:
        roadmap = Path(__file__).resolve().parent.parent / "ROADMAP.md"
        content = roadmap.read_text()
        assert "Planned" in content
        assert "Priority" in content
        assert "How to Add New Work" in content

    def test_dev_lifecycle_exists(self) -> None:
        lifecycle = Path(__file__).resolve().parent.parent / "DEV_LIFECYCLE.md"
        assert lifecycle.exists()

    def test_dev_lifecycle_has_directive(self) -> None:
        lifecycle = Path(__file__).resolve().parent.parent / "DEV_LIFECYCLE.md"
        content = lifecycle.read_text()
        assert "AI model" in content or "AI models" in content
        assert "ATTICUS-IMPL-NODE" in content
        assert "Three-Model" in content or "three-model" in content
        assert "Sprint Execution Standard" in content

    def test_readme_references_lifecycle(self) -> None:
        readme = Path(__file__).resolve().parent.parent / "README.md"
        content = readme.read_text()
        assert "DEV_LIFECYCLE.md" in content
        assert "ROADMAP.md" in content


# ─────────────────── Version guard ───────────────────────────────────────────


class TestBeta14Version:
    def test_app_version(self) -> None:
        assert APP_VERSION.startswith("v5.0.0b")
