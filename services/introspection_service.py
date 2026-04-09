"""
services/introspection_service.py
──────────────────────────────────
On-demand runtime introspection for ATTICUS v5.0.0-beta.2.

Provides a low-overhead snapshot of runtime state including memory
usage, threads, active workers/sessions, loaded component counts,
and launch provenance.  Runs on demand only — no continuous polling.

Future: This service preserves a clean path for a deferred diagnostic/
catalog database.  Component identifiers collected here can later be
persisted to a separate SQLite store without changing the snapshot API.

This module does NOT import Tkinter.
"""
from __future__ import annotations

import os
import sys
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime

from core.component_identity import get_component_registry
from core.logging_config import get_logger
from core.trace_context import trace_fields
from core.types import APP_VERSION, SCHEMA_VERSION

log = get_logger("introspection_service")


@dataclass(frozen=True, slots=True)
class RuntimeSnapshot:
    """Frozen on-demand snapshot of ATTICUS runtime state."""

    timestamp: str
    app_version: str
    schema_version: int
    python_version: str
    python_executable: str

    # Memory
    memory_rss_bytes: int | None  # Resident Set Size (None if unavailable)

    # Threads
    thread_count: int
    thread_names: tuple[str, ...]

    # Workers / sessions
    active_worker_count: int
    active_worker_ids: tuple[str, ...]

    # Components
    registered_component_count: int
    component_ids: tuple[str, ...]

    # Launch provenance
    entry_argv0: str
    cwd: str
    sys_path_0: str

    # Optional extras
    extras: dict[str, object] = field(default_factory=dict)


def _get_memory_rss() -> int | None:
    """Get current process RSS in bytes.  Returns None if unavailable."""
    try:
        import resource
        # POSIX: ru_maxrss is in kilobytes on Linux, bytes on macOS
        usage = resource.getrusage(resource.RUSAGE_SELF)
        rss_kb = usage.ru_maxrss
        if sys.platform == "darwin":
            return rss_kb  # already bytes on macOS
        return rss_kb * 1024  # KB → bytes on Linux
    except (ImportError, AttributeError):
        pass
    # Windows fallback via ctypes (best-effort).
    # BUG-003 fix: try kernel32.K32GetProcessMemoryInfo first (Win7+),
    # fall back to psapi, and log specific failure reasons.
    if sys.platform == "win32":
        return _get_memory_rss_windows()
    return None


def _get_memory_rss_windows() -> int | None:
    """Windows-specific RSS retrieval with diagnostic logging."""
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        log.warning("Windows RSS: ctypes not available")
        return None

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)

    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetCurrentProcess()
    except (AttributeError, OSError) as exc:
        log.warning("Windows RSS: cannot get process handle: %s", exc)
        return None

    # Modern path: K32GetProcessMemoryInfo (kernel32, Win7+)
    try:
        if kernel32.K32GetProcessMemoryInfo(
            handle, ctypes.byref(counters), counters.cb,
        ):
            return int(counters.WorkingSetSize)
        log.debug("Windows RSS: K32GetProcessMemoryInfo returned false, trying psapi")
    except (AttributeError, OSError) as exc:
        log.debug("Windows RSS: K32 path unavailable (%s), trying psapi", exc)

    # Legacy path: psapi.GetProcessMemoryInfo
    try:
        psapi = ctypes.windll.psapi  # type: ignore[attr-defined]
        if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return int(counters.WorkingSetSize)
        log.warning("Windows RSS: psapi.GetProcessMemoryInfo returned false")
    except (AttributeError, OSError) as exc:
        log.warning("Windows RSS: psapi path failed: %s", exc)

    return None


def capture_snapshot(
    *,
    worker_ids: tuple[str, ...] = (),
) -> RuntimeSnapshot:
    """Capture an on-demand runtime snapshot.

    Parameters:
        worker_ids: Active worker session IDs from WorkerRegistry.
                    Pass an empty tuple if registry is unavailable.
    """
    log.debug("capture_snapshot: workers=%d  %s", len(worker_ids), trace_fields())
    threads = threading.enumerate()
    registry = get_component_registry()

    snapshot = RuntimeSnapshot(
        timestamp=datetime.now(tz=UTC).isoformat(timespec="seconds"),
        app_version=APP_VERSION,
        schema_version=SCHEMA_VERSION,
        python_version=sys.version.split()[0],
        python_executable=sys.executable,
        memory_rss_bytes=_get_memory_rss(),
        thread_count=len(threads),
        thread_names=tuple(t.name for t in threads),
        active_worker_count=len(worker_ids),
        active_worker_ids=worker_ids,
        registered_component_count=len(registry),
        component_ids=tuple(registry.keys()),
        entry_argv0=sys.argv[0] if sys.argv else "<empty>",
        cwd=os.getcwd(),
        sys_path_0=sys.path[0] if sys.path else "<empty>",
    )

    log.info(
        "Runtime snapshot captured: version=%s threads=%d workers=%d components=%d  %s",
        snapshot.app_version, snapshot.thread_count,
        snapshot.active_worker_count, snapshot.registered_component_count,
        trace_fields(),
    )
    return snapshot


def format_snapshot_text(snapshot: RuntimeSnapshot) -> str:
    """Format a RuntimeSnapshot as structured text for display."""
    mem_mb = f"{snapshot.memory_rss_bytes / (1024 * 1024):.1f} MB" if snapshot.memory_rss_bytes else "unavailable"
    lines = [
        "═══ ATTICUS Runtime Snapshot ═══",
        f"Timestamp:        {snapshot.timestamp}",
        f"App Version:      {snapshot.app_version}",
        f"Schema Version:   {snapshot.schema_version}",
        f"Python:           {snapshot.python_version} ({snapshot.python_executable})",
        "",
        f"Memory (RSS):     {mem_mb}",
        f"Threads:          {snapshot.thread_count}",
    ]
    for name in snapshot.thread_names:
        lines.append(f"  - {name}")
    lines.append("")
    lines.append(f"Active Workers:   {snapshot.active_worker_count}")
    for wid in snapshot.active_worker_ids:
        lines.append(f"  - {wid}")
    lines.append("")
    lines.append(f"Components:       {snapshot.registered_component_count}")
    for cid in snapshot.component_ids:
        lines.append(f"  - {cid}")
    lines.append("")
    lines.append("── Launch Provenance ──")
    lines.append(f"argv[0]:          {snapshot.entry_argv0}")
    lines.append(f"cwd:              {snapshot.cwd}")
    lines.append(f"sys.path[0]:      {snapshot.sys_path_0}")
    lines.append("═══════════════════════════════")
    return "\n".join(lines)
