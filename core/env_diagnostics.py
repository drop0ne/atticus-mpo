"""
core/env_diagnostics.py
───────────────────────
Pure-Python environment diagnostics for ATTICUS.

No external dependencies — uses os.sysconf (POSIX) and ctypes (Windows)
for RAM detection.
"""
from __future__ import annotations

import contextlib
import importlib
import importlib.metadata as metadata
import os
import platform
import site
import struct
import sys
import tomllib
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from core.logging_config import get_logger

log = get_logger("env_diagnostics")


class HardwareTier(Enum):
    """Hardware capability tier derived from RAM and architecture."""

    LOW = "LOW (<= 4 GB or 32-bit)"
    MEDIUM = "MEDIUM (<= 8 GB)"
    HIGH = "HIGH (> 8 GB)"


@dataclass(frozen=True, slots=True)
class EnvReport:
    python_executable: str
    python_version: str
    architecture: tuple[str, str]  # e.g., ('64bit', 'ELF') or ('64bit', 'WindowsPE')
    maxsize: int                   # sys.maxsize — 2^63-1 on 64-bit
    venv_path: str | None
    site_packages: tuple[str, ...]  # resolved site/user package paths
    pip_version: str
    pip_executable: str | None
    atticus_version: str
    packages: dict[str, str | None]
    total_ram_bytes: int | None = None

    @property
    def is_venv(self) -> bool:
        """True if running inside a virtual environment."""
        return self.venv_path is not None

    @property
    def runtime_provenance(self) -> str:
        """Human-readable runtime provenance summary."""
        parts = [f"Atticus {self.atticus_version}"]
        parts.append(f"Python {self.python_version.split()[0]}")
        parts.append(f"Executable: {self.python_executable}")
        if self.is_venv:
            parts.append(f"Venv: {self.venv_path}")
        else:
            parts.append("Venv: NOT ACTIVE (system interpreter)")
        return " | ".join(parts)

    @property
    def is_64bit(self) -> bool:
        """True if the interpreter is 64-bit (pointer size >= 8 bytes)."""
        return struct.calcsize("P") >= 8

    @property
    def hardware_tier(self) -> HardwareTier:
        """Derive hardware tier from RAM and architecture."""
        if not self.is_64bit:
            return HardwareTier.LOW
        if self.total_ram_bytes is None:
            return HardwareTier.MEDIUM  # Safe fallback when detection fails
        gb = self.total_ram_bytes / (1024 ** 3)
        if gb <= 4.5:  # 4.5 to account for hardware reservations
            return HardwareTier.LOW
        if gb <= 8.5:
            return HardwareTier.MEDIUM
        return HardwareTier.HIGH


_PACKAGE_SPECS: tuple[tuple[str, str, str], ...] = (
    ("openai", "openai", "openai"),
    ("anthropic", "anthropic", "anthropic"),
    ("google-genai", "google.genai", "google-genai"),
    ("keyring", "keyring", "keyring"),
    ("pytest", "pytest", "pytest"),
    ("mypy", "mypy", "mypy"),
    ("ruff", "ruff", "ruff"),
)


def _detect_venv_path() -> str | None:
    if sys.prefix != getattr(sys, "base_prefix", sys.prefix):
        return sys.prefix
    return None


def _guess_pip_executable() -> str | None:
    python_path = Path(sys.executable)
    candidate_names = ("pip.exe", "pip")
    for name in candidate_names:
        candidate = python_path.parent / name
        if candidate.exists():
            return str(candidate)
    return None


def _version_from_metadata(distribution_name: str) -> str | None:
    try:
        return metadata.version(distribution_name)
    except metadata.PackageNotFoundError:
        return None


def _atticus_version() -> str:
    """Return the canonical runtime version from core.types.APP_VERSION.

    This is the single source of truth. Falls back to pyproject.toml
    only if the import fails (which should not happen in a working install).
    """
    try:
        from core.types import APP_VERSION
        return APP_VERSION
    except ImportError:
        pass
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    if pyproject.exists():
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            project = data.get("project")
            if isinstance(project, dict):
                value = project.get("version")
                if isinstance(value, str) and value:
                    return f"v{value}"
        except (OSError, tomllib.TOMLDecodeError):
            pass
    return "unknown"


def _package_status(module_name: str, distribution_name: str) -> str | None:
    if _version_from_metadata(distribution_name) is not None:
        return _version_from_metadata(distribution_name)
    try:
        module = importlib.import_module(module_name)
    except (ImportError, AttributeError):  # optional module — version detection best-effort
        return None
    version = getattr(module, "__version__", None)
    return version if isinstance(version, str) and version else None


def _detect_system_ram() -> int | None:
    """Detect total physical RAM in bytes using pure-Python methods.

    POSIX: os.sysconf('SC_PHYS_PAGES') * os.sysconf('SC_PAGE_SIZE')
    Windows: ctypes.windll.kernel32.GlobalMemoryStatusEx

    Returns None if detection fails.  Never raises.
    """
    try:
        # POSIX (Linux, macOS)
        if (
            sys.platform != "win32"
            and hasattr(os, "sysconf")
            and "SC_PHYS_PAGES" in os.sysconf_names
            and "SC_PAGE_SIZE" in os.sysconf_names
        ):
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            if pages > 0 and page_size > 0:
                return pages * page_size

        # Windows
        if platform.system() == "Windows":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            windll = getattr(ctypes, "windll", None)
            if windll is not None:
                ok: bool = windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
                if ok:
                    return int(stat.ullTotalPhys)
    except Exception:  # ctypes/platform boundary — best-effort RAM detection
        pass
    return None


def get_env_report() -> EnvReport:
    packages = {
        package_name: _package_status(module_name, distribution_name)
        for package_name, module_name, distribution_name in _PACKAGE_SPECS
    }
    pip_version = _version_from_metadata("pip") or "unknown"
    # Resolve site-packages paths safely
    site_paths: list[str] = []
    with contextlib.suppress(Exception):
        site_paths.extend(site.getsitepackages())
    with contextlib.suppress(Exception):
        user_site = site.getusersitepackages()
        if isinstance(user_site, str):
            site_paths.append(user_site)
    return EnvReport(
        python_executable=sys.executable,
        python_version=sys.version,
        architecture=platform.architecture(),
        maxsize=sys.maxsize,
        venv_path=_detect_venv_path(),
        site_packages=tuple(site_paths),
        pip_version=pip_version,
        pip_executable=_guess_pip_executable(),
        atticus_version=_atticus_version(),
        packages=packages,
        total_ram_bytes=_detect_system_ram(),
    )
