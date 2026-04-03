"""
core/errors.py
──────────────
Typed exception hierarchy for Dual LLM Workbench v3.2.
"""
from __future__ import annotations


class WorkbenchError(Exception):
    """Base for all application exceptions."""

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.message = message      # safe for display in UI
        self.detail = detail        # developer detail, not shown to end users


class ProviderError(WorkbenchError):
    """LLM provider call failed."""


class ProviderAuthError(ProviderError):
    """Authentication failed (bad/missing key)."""


class ProviderRateLimitError(ProviderError):
    """Provider rate limit hit."""


class ConfigError(WorkbenchError):
    """Invalid or missing configuration."""


class PersistenceError(WorkbenchError):
    """Storage read/write failure."""


class MigrationError(PersistenceError):
    """Database schema migration failed."""


class PluginError(WorkbenchError):
    """Plugin execution failed."""


class CodeRunnerDisabledError(PluginError):
    """CodeRunnerPlugin called but one or both execution gates are closed."""
    def __init__(self, reason: str = "") -> None:
        msg = "Code runner is disabled."
        if reason:
            msg = f"Code runner is disabled: {reason}"
        super().__init__(msg, detail=reason)


# Backward-compatibility alias — removed in v4
SandboxDisabledError = CodeRunnerDisabledError
