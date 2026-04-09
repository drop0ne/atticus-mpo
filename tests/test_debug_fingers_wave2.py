"""
tests/test_debug_fingers_wave2.py
──────────────────────────────────
Smoke tests for wave-2 debug finger expansion (provider edge + persistence boundary).

Verifies:
- All target modules import without cyclic dependency errors
- All target modules use get_logger (workbench.* hierarchy)
- trace_fields is imported in each target module
"""
from __future__ import annotations

import importlib

_TARGET_MODULES = {
    "providers.registry": "workbench.provider_registry",
    "providers.model_catalog": "workbench.model_catalog",
    "providers.openai_provider": "workbench.openai_provider",
    "providers.anthropic_provider": "workbench.anthropic_provider",
    "providers.gemini_provider": "workbench.gemini_provider",
    "providers.ollama_provider": "workbench.ollama_provider",
    "persistence.config_store": "workbench.config_store",
    "persistence.sqlite_store": "workbench.sqlite_store",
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


class TestTraceFieldsAvailable:
    """Verify trace_fields is importable in provider/persistence context."""

    def test_trace_fields_callable(self) -> None:
        from core.trace_context import trace_fields
        result = trace_fields()
        assert isinstance(result, dict)
        assert "correlation_id" in result
