"""Canonical path migration helpers for Atticus."""
from __future__ import annotations

import contextlib
import shutil
from pathlib import Path

from core.logging_config import get_logger
from core.trace_context import trace_fields

log = get_logger("path_migration")

_CANONICAL_DIRNAME = ".atticus"
_LEGACY_DIRNAME = ".dual_llm_workbench"
_MARKER_NAME = ".migrated_from_workbench"


def _home_dir() -> Path:
    return Path.home()


def _canonical_dir() -> Path:
    return _home_dir() / _CANONICAL_DIRNAME


def _legacy_dir() -> Path:
    return _home_dir() / _LEGACY_DIRNAME


def _marker_path() -> Path:
    return _canonical_dir() / _MARKER_NAME


def ensure_atticus_dir() -> Path:
    """Return the canonical Atticus config directory (~/.atticus/).

    Behavior:
    - If ~/.atticus already exists, use it as-is.
    - If ~/.atticus does not exist but ~/.dual_llm_workbench does, copy the
      legacy directory contents into ~/.atticus and write a marker file.
    - If neither exists, create ~/.atticus.
    - Never raise on migration failure; log and continue with the best path
      that could be prepared.
    """
    atticus_dir = _canonical_dir()
    legacy_dir = _legacy_dir()
    marker_path = _marker_path()

    log.debug("ensure_atticus_dir: checking existing=%s legacy=%s  %s", atticus_dir.exists(), legacy_dir.exists(), trace_fields())

    if atticus_dir.exists():
        with contextlib.suppress(OSError):
            atticus_dir.mkdir(parents=True, exist_ok=True)
        log.info("Using existing Atticus directory: %s", atticus_dir)
        return atticus_dir

    if legacy_dir.exists() and legacy_dir.is_dir():
        migration_ok = True
        try:
            atticus_dir.mkdir(parents=True, exist_ok=True)
            for child in legacy_dir.iterdir():
                destination = atticus_dir / child.name
                if destination.exists():
                    continue
                try:
                    if child.is_dir():
                        shutil.copytree(child, destination)
                    else:
                        shutil.copy2(child, destination)
                except OSError as exc:
                    migration_ok = False
                    log.warning(
                        "Failed to migrate %s to %s: %s", child, destination, exc
                    )
            if migration_ok:
                marker_path.write_text(
                    "migrated from ~/.dual_llm_workbench\n", encoding="utf-8"
                )
                log.info(
                    "Migrated legacy workbench directory from %s to %s",
                    legacy_dir,
                    atticus_dir,
                )
            else:
                log.warning(
                    "Legacy migration from %s to %s completed with warnings; using Atticus dir.",
                    legacy_dir,
                    atticus_dir,
                )
            return atticus_dir
        except OSError as exc:
            log.warning(
                "Could not create Atticus directory %s while migrating from %s: %s",
                atticus_dir,
                legacy_dir,
                exc,
            )
            return legacy_dir

    try:
        atticus_dir.mkdir(parents=True, exist_ok=True)
        log.info("Created fresh Atticus directory: %s", atticus_dir)
        return atticus_dir
    except OSError as exc:
        log.warning("Could not create Atticus directory %s: %s", atticus_dir, exc)
        return atticus_dir
