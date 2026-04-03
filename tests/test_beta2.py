"""
tests/test_beta2.py
───────────────────
v5.0.0-beta.2 acceptance tests:
  Part 1 — Bootstrap log bridge
  Part 2 — Introspection service
  Part 3 — Component identity
  Part 4 — Debug surface (headless-safe)
  Part 5 — PROCESS_PIPELINE.md
"""
from __future__ import annotations

from pathlib import Path

import pytest

from core.component_identity import (
    ComponentInfo,
    get_component,
    get_component_registry,
    register_component,
)
from core.logging_config import get_live_log_entries, get_logger
from core.types import APP_VERSION
from services.introspection_service import (
    RuntimeSnapshot,
    capture_snapshot,
    format_snapshot_text,
)

# ─────────────────── Part 1: Bootstrap Log Bridge ────────────────────────────


class TestBootstrapLogBridge:
    """Early launch-guard logs must reach the durable in-memory sink."""

    def test_launch_guard_uses_durable_logger(self) -> None:
        """launch_guard's logger should be under the workbench.* namespace."""
        from core.launch_guard import _log
        assert _log.name.startswith("workbench."), (
            f"Expected workbench.* namespace, got {_log.name}"
        )

    def test_durable_logger_reaches_memory_sink(self) -> None:
        """Messages sent via get_logger should appear in live log entries."""
        from core.logging_config import configure_logging
        configure_logging()  # ensure handlers are wired
        test_logger = get_logger("test_bridge_probe")
        marker = "BRIDGE_PROBE_0xDEAD"
        test_logger.info(marker)
        entries = get_live_log_entries()
        texts = [e.formatted_text for e in entries]
        assert any(marker in t for t in texts), (
            f"Marker {marker!r} not found in {len(texts)} live log entries"
        )

    def test_launch_guard_provenance_reaches_sink(self) -> None:
        """Stage A provenance logs should reach the live log sink."""
        from core.logging_config import configure_logging
        configure_logging()  # ensure handlers are wired
        from core.launch_guard import validate_stage_a
        real_root = Path(__file__).resolve().parent.parent
        validate_stage_a(app_root=real_root)
        entries = get_live_log_entries()
        texts = [e.formatted_text for e in entries]
        assert any("Launch Provenance" in t for t in texts)


# ─────────────────── Part 2: Introspection Service ───────────────────────────


class TestIntrospectionService:
    """On-demand runtime snapshot must return expected structure."""

    def test_snapshot_returns_frozen_dataclass(self) -> None:
        snap = capture_snapshot()
        assert isinstance(snap, RuntimeSnapshot)
        with pytest.raises(AttributeError):
            snap.app_version = "tampered"  # type: ignore[misc]

    def test_snapshot_has_version(self) -> None:
        snap = capture_snapshot()
        assert snap.app_version == APP_VERSION

    def test_snapshot_has_threads(self) -> None:
        snap = capture_snapshot()
        assert snap.thread_count >= 1
        assert len(snap.thread_names) >= 1
        assert "MainThread" in snap.thread_names

    def test_snapshot_has_components(self) -> None:
        snap = capture_snapshot()
        assert snap.registered_component_count > 0
        assert len(snap.component_ids) > 0

    def test_snapshot_has_python_info(self) -> None:
        import sys
        snap = capture_snapshot()
        assert snap.python_version == sys.version.split()[0]
        assert snap.python_executable == sys.executable

    def test_snapshot_with_worker_ids(self) -> None:
        snap = capture_snapshot(worker_ids=("w1", "w2"))
        assert snap.active_worker_count == 2
        assert snap.active_worker_ids == ("w1", "w2")

    def test_format_snapshot_text(self) -> None:
        snap = capture_snapshot()
        text = format_snapshot_text(snap)
        assert "Runtime Snapshot" in text
        assert APP_VERSION in text
        assert "Threads:" in text
        assert "Components:" in text
        assert "Launch Provenance" in text

    def test_memory_rss_is_populated(self) -> None:
        """Memory RSS should be non-None on Linux/macOS."""
        import sys
        snap = capture_snapshot()
        if sys.platform in ("linux", "darwin"):
            assert snap.memory_rss_bytes is not None
            assert snap.memory_rss_bytes > 0


# ─────────────────── Part 3: Component Identity ─────────────────────────────


class TestComponentIdentity:
    """Stable component IDs for major structural objects."""

    def test_register_and_retrieve(self) -> None:
        info = register_component(
            "test_component_xyz",
            category="test",
            module="tests.test_beta2",
            purpose="Unit test component",
        )
        assert isinstance(info, ComponentInfo)
        assert info.component_id == "test_component_xyz"
        retrieved = get_component("test_component_xyz")
        assert retrieved is not None
        assert retrieved.purpose == "Unit test component"

    def test_builtin_registrations_present(self) -> None:
        registry = get_component_registry()
        # Core headless components should be auto-registered
        assert "worker_registry" in registry
        assert "worker_factory" in registry
        assert "cost_service" in registry
        assert "audit_service" in registry
        assert "sampling_resolver" in registry
        assert "launch_guard" in registry
        assert "introspection_service" in registry

    def test_component_info_frozen(self) -> None:
        info = register_component(
            "frozen_test",
            category="test",
            module="tests.test_beta2",
            purpose="Frozen test",
        )
        with pytest.raises(AttributeError):
            info.purpose = "modified"  # type: ignore[misc]

    def test_registry_snapshot_is_copy(self) -> None:
        reg1 = get_component_registry()
        reg2 = get_component_registry()
        assert reg1 is not reg2  # different dict instances

    def test_get_nonexistent_returns_none(self) -> None:
        assert get_component("nonexistent_xyz_999") is None

    def test_component_has_category_and_module(self) -> None:
        info = get_component("worker_registry")
        assert info is not None
        assert info.category == "service"
        assert info.module == "services.worker_registry"
        assert info.symbol_name == "WorkerRegistry"


# ─────────────────── Part 4: Debug Surface (headless) ────────────────────────


class TestDebugSurface:
    """Debug surface integration path exercised at unit level."""

    def test_snapshot_can_be_formatted_for_display(self) -> None:
        """The snapshot → text pipeline works end-to-end."""
        snap = capture_snapshot(worker_ids=("worker-abc",))
        text = format_snapshot_text(snap)
        assert "worker-abc" in text
        assert "Active Workers:" in text

    def test_snapshot_includes_component_ids(self) -> None:
        snap = capture_snapshot()
        text = format_snapshot_text(snap)
        assert "worker_registry" in text
        assert "launch_guard" in text


# ─────────────────── Part 5: PROCESS_PIPELINE.md ─────────────────────────────


class TestProcessPipeline:
    """PROCESS_PIPELINE.md must exist and contain key content."""

    def test_file_exists(self) -> None:
        path = Path(__file__).resolve().parent.parent / "PROCESS_PIPELINE.md"
        assert path.exists()

    def test_has_active_phase(self) -> None:
        path = Path(__file__).resolve().parent.parent / "PROCESS_PIPELINE.md"
        content = path.read_text()
        assert "Current Active Phase" in content
        assert "Beta Hardening" in content

    def test_has_deferred_tracks(self) -> None:
        path = Path(__file__).resolve().parent.parent / "PROCESS_PIPELINE.md"
        content = path.read_text()
        assert "Deferred" in content
        assert "Diagnostic" in content or "Catalog" in content

    def test_has_anti_debt_rules(self) -> None:
        path = Path(__file__).resolve().parent.parent / "PROCESS_PIPELINE.md"
        content = path.read_text()
        assert "Anti-Tech-Debt" in content

    def test_has_instrumentation_policy(self) -> None:
        path = Path(__file__).resolve().parent.parent / "PROCESS_PIPELINE.md"
        content = path.read_text()
        assert "Instrumentation" in content
        assert "On-demand" in content

    def test_aligned_with_other_files(self) -> None:
        path = Path(__file__).resolve().parent.parent / "PROCESS_PIPELINE.md"
        content = path.read_text()
        assert "ROADMAP.md" in content
        assert "DEV_LIFECYCLE.md" in content


# ─────────────────── Version guard ───────────────────────────────────────────


class TestBeta2Version:
    def test_app_version(self) -> None:
        assert APP_VERSION == "v5.0.0b6"
