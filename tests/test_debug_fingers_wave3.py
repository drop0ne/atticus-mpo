"""
tests/test_debug_fingers_wave3.py
──────────────────────────────────
Smoke tests for wave-3 debug finger expansion.

Verifies:
- All target modules import without cyclic dependency errors
- All target modules use get_logger (workbench.* hierarchy)
- audit_service.record() contains no log.debug/log.info calls (I/O guard)
"""
from __future__ import annotations

import importlib
import inspect
import textwrap

_TARGET_MODULES = {
    "services.transcript_export": "workbench.transcript_export",
    "services.worker_registry": "workbench.worker_registry",
    "services.audit_service": "workbench.audit_service",
    "services.introspection_service": "workbench.introspection_service",
    "plugins.registry": "workbench.plugin_registry",
    "core.file_utils": "workbench.file_utils",
    "core.templating": "workbench.templating",
    "persistence.path_migration": "workbench.path_migration",
}


class TestModuleImportability:
    """Verify all wave-3 target modules import without cyclic dependency errors."""

    def test_all_targets_import(self) -> None:
        for mod_path in _TARGET_MODULES:
            mod = importlib.import_module(mod_path)
            assert mod is not None, f"Failed to import {mod_path}"


class TestLoggerNaming:
    """Verify all target modules use get_logger under workbench.* hierarchy."""

    def test_all_loggers_under_workbench(self) -> None:
        for mod_path, expected_name in _TARGET_MODULES.items():
            mod = importlib.import_module(mod_path)
            logger = getattr(mod, "log", None)
            assert logger is not None, f"{mod_path} has no module-level 'log'"
            assert logger.name == expected_name, (
                f"{mod_path}: logger.name={logger.name!r}, "
                f"expected={expected_name!r}"
            )


class TestAuditServiceIOGuard:
    """Verify audit_service.record() does NOT contain per-turn logging."""

    def test_record_has_no_debug_or_info_logging(self) -> None:
        from services.audit_service import AuditService
        source = textwrap.dedent(inspect.getsource(AuditService.record))
        # record() should only have the existing log.warning for failures
        assert "log.debug" not in source, (
            "audit_service.record() must not contain log.debug — "
            "it fires on every turn append and would create per-turn spam"
        )
        assert "log.info" not in source, (
            "audit_service.record() must not contain log.info — "
            "it fires on every turn append and would create per-turn spam"
        )


class TestTraceFieldsCallable:
    """Verify trace_fields is importable and callable."""

    def test_trace_fields_returns_dict(self) -> None:
        from core.trace_context import trace_fields
        result = trace_fields()
        assert isinstance(result, dict)
        assert "correlation_id" in result
