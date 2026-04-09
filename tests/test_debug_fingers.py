"""
tests/test_debug_fingers.py
────────────────────────────
Smoke tests for wave-1 debug finger expansion.

Verifies:
- All target modules import without cyclic dependency errors
- All target modules use get_logger (workbench.* hierarchy)
- trace_fields is importable and callable from each target context
"""
from __future__ import annotations

import importlib

# The 8 target modules and their expected logger names
_TARGET_MODULES = {
    "services.conversation_service": "workbench.conversation_service",
    "services.viewmodel": "workbench.viewmodel",
    "services.orchestrator": "workbench.orchestrator",
    "services.session_turn_adapter": "workbench.session_turn_adapter",
    "services.engine_bridge": "workbench.engine_bridge",
    "services.catalog_controller": "workbench.catalog_controller",
    "services.settings_controller": "workbench.settings_controller",
    "services.state_controller": "workbench.state_controller",
}


class TestModuleImportability:
    """Verify all target modules import without cyclic dependency errors."""

    def test_all_targets_import(self) -> None:
        for mod_path in _TARGET_MODULES:
            mod = importlib.import_module(mod_path)
            assert mod is not None, f"Failed to import {mod_path}"


class TestLoggerNaming:
    """Verify all target modules use get_logger under the workbench.* hierarchy."""

    def test_all_loggers_under_workbench(self) -> None:
        for mod_path, expected_name in _TARGET_MODULES.items():
            mod = importlib.import_module(mod_path)
            logger = getattr(mod, "log", None)
            assert logger is not None, f"{mod_path} has no module-level 'log'"
            assert logger.name == expected_name, (
                f"{mod_path}: logger.name={logger.name!r}, "
                f"expected={expected_name!r}"
            )


class TestTraceFieldsCallable:
    """Verify trace_fields is importable and callable."""

    def test_trace_fields_returns_dict(self) -> None:
        from core.trace_context import trace_fields
        result = trace_fields()
        assert isinstance(result, dict)
        assert "correlation_id" in result
        assert "session_id" in result
        assert "worker_id" in result
        assert "actor" in result
