"""
core/launch_guard.py
─────────────────────
Early bootstrap validation for ATTICUS v5.0.0-beta.1.4.

This module uses ONLY stdlib imports.  It must be importable and
executable before any broad ATTICUS-internal imports occur, so it
can detect fractured launch contexts before they cause confusing
import-path failures.

Stages:
  Stage A — stdlib-only path/root checks (missing sibling dirs)
  Stage B — post-import provenance verification (module __file__ roots)

Usage in main.py:
    from core.launch_guard import validate_launch_context
    validate_launch_context()   # exits non-zero on failure
    # ... safe to import broad internals ...
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

# beta.2: Use durable logger when available; fall back to stdlib if not.
try:
    from core.logging_config import get_logger as _get_durable_logger
    _log = _get_durable_logger("launch_guard")
except ImportError:
    _log = logging.getLogger("atticus.launch_guard")

# Critical sibling directories that MUST exist under the app root
# for ATTICUS to function.
REQUIRED_SIBLINGS: tuple[str, ...] = ("core", "ui", "services", "providers")

# Modules to probe for provenance verification in Stage B.
# These are imported lazily only after Stage A passes.
PROVENANCE_PROBE_MODULES: tuple[str, ...] = (
    "core.types",
    "ui.app",
    "ui.qt_workbench",
    "services.cost_service",
)


class LaunchContextError(SystemExit):
    """Raised when ATTICUS detects a fractured launch context."""


def _resolve_app_root(entry_file: str | None = None) -> Path:
    """Resolve the expected application root directory.

    Uses the directory containing the entry file (main.py) or,
    if not determinable, the directory containing this module.
    """
    if entry_file:
        p = Path(entry_file).resolve().parent
        if p.exists():
            return p
    # Fallback: this module lives in <app_root>/core/
    return Path(__file__).resolve().parent.parent


def _log_early_provenance(app_root: Path) -> None:
    """Log early bootstrap provenance using stdlib only."""
    _log.info("=== ATTICUS Launch Provenance ===")
    _log.info("  sys.argv[0]  = %s", sys.argv[0] if sys.argv else "<empty>")
    _log.info("  entry file   = %s", sys.argv[0] if sys.argv else "<unknown>")
    _log.info("  resolved root= %s", app_root)
    _log.info("  cwd          = %s", os.getcwd())
    _log.info("  sys.path[0]  = %s", sys.path[0] if sys.path else "<empty>")
    _log.info("  sys.executable = %s", sys.executable)
    _log.info("================================")


def validate_stage_a(app_root: Path | None = None) -> Path:
    """Stage A: stdlib-only structural validation.

    Checks that required sibling directories exist under the app root.
    Returns the validated app root on success.
    Raises LaunchContextError on failure.
    """
    root = app_root or _resolve_app_root(
        sys.argv[0] if sys.argv else None,
    )
    _log_early_provenance(root)

    missing: list[str] = []
    for name in REQUIRED_SIBLINGS:
        sibling = root / name
        if not sibling.is_dir():
            missing.append(name)

    if missing:
        msg = (
            f"ATTICUS Launch Error: Missing critical application directories: "
            f"{', '.join(missing)}.\n"
            f"Expected app root: {root}\n"
            f"Run the program only from a fully extracted application folder.\n"
            f"If you extracted from a ZIP archive, ensure all contents were "
            f"extracted to a single folder before running."
        )
        _log.critical(msg)
        # Also write to stderr in case logging is not visible
        print(msg, file=sys.stderr)
        raise LaunchContextError(1)

    _log.info("Stage A PASS: all required siblings found under %s", root)
    return root


def validate_stage_b(app_root: Path) -> None:
    """Stage B: post-import provenance verification.

    After Stage A passes and minimal internal imports are safe,
    verify that critical modules resolve under the expected app root.
    If a module resolves outside the root, the launch context is
    compromised (e.g., stale editable install hijacking imports).

    Raises LaunchContextError if a critical module resolves outside root.
    """
    from importlib.util import find_spec

    resolved_root = app_root.resolve()
    offenders: list[tuple[str, str]] = []

    for mod_name in PROVENANCE_PROBE_MODULES:
        try:
            spec = find_spec(mod_name)
        except ImportError:
            _log.warning("Provenance probe: cannot import %s", mod_name)
            continue

        # Resolve the UI path without importing a second GUI toolkit at startup.
        mod_file = spec.origin if spec is not None else None
        if mod_file is None:
            _log.warning("Provenance probe: %s has no __file__", mod_name)
            continue

        mod_path = Path(mod_file).resolve()
        _log.info("  Provenance: %s → %s", mod_name, mod_path)

        # Check if the module resolves under the expected root
        try:
            mod_path.relative_to(resolved_root)
        except ValueError:
            offenders.append((mod_name, str(mod_path)))
            _log.critical(
                "PROVENANCE VIOLATION: %s resolved to %s "
                "(expected under %s)",
                mod_name, mod_path, resolved_root,
            )

    if offenders:
        details = "\n".join(
            f"  - {name}: {path}" for name, path in offenders
        )
        msg = (
            f"ATTICUS Launch Error: Critical modules resolved outside the "
            f"expected application root.\n"
            f"Expected root: {resolved_root}\n"
            f"Offending modules:\n{details}\n"
            f"This typically indicates a stale editable install or "
            f"conflicting package on sys.path. Remove stale installs and "
            f"relaunch from the correct application directory."
        )
        _log.critical(msg)
        print(msg, file=sys.stderr)
        raise LaunchContextError(1)

    _log.info("Stage B PASS: all probed modules resolve under %s", resolved_root)


def validate_launch_context(app_root: Path | None = None) -> Path:
    """Full launch context validation (Stage A + Stage B).

    Call this before any broad ATTICUS imports in main.py.
    Returns the validated app root.
    Exits non-zero on failure.
    """
    root = validate_stage_a(app_root)
    validate_stage_b(root)
    return root
