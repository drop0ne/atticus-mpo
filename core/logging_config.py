"""
core/logging_config.py
──────────────────────
Structured logging for Atticus.

Rules:
- Log to file + stderr + in-memory live log
- Redact any string that looks like an API key (sk-..., ant-...)
- Never log SecretStr values (SecretStr.__str__ returns REDACTED anyway)
- Log file: ~/.atticus/app.log (rotating, 5 MB x 3)
- In-memory ring buffer: 5000 structured entries, thread-safe
- Structured entries carry level for UI filtering (D121)
"""
from __future__ import annotations

import logging
import logging.handlers
import re
import sys
import threading
import types
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

_KEY_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9\-_]{20,}|ant-[A-Za-z0-9\-_]{20,}|Bearer [A-Za-z0-9\-_.~+/]+=*)",
    re.IGNORECASE,
)

LOG_DIR = Path.home() / ".atticus"
LOG_FILE = LOG_DIR / "app.log"
LIVE_LOG_MAX_LINES: Final[int] = 5000


@dataclass(frozen=True, slots=True)
class LogEntry:
    """Structured log entry for UI filtering."""

    level: int  # logging.DEBUG / INFO / WARNING / ERROR / CRITICAL
    formatted_text: str


_LIVE_LOG_LOCK = threading.Lock()
_LIVE_LOG_ENTRIES: deque[LogEntry] = deque(maxlen=LIVE_LOG_MAX_LINES)


def _redact_string(value: str) -> str:
    return _KEY_PATTERN.sub("**REDACTED**", value)


def _redact_value(value: object) -> object:
    if isinstance(value, str):
        return _redact_string(value)
    if isinstance(value, bytes):
        return _redact_string(value.decode("utf-8", errors="replace"))
    if isinstance(value, tuple):
        return tuple(_redact_value(v) for v in value)
    if isinstance(value, list):
        return [_redact_value(v) for v in value]
    if isinstance(value, dict):
        return {k: _redact_value(v) for k, v in value.items()}
    return value


class _RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _redact_string(record.msg)
        else:
            record.msg = _redact_value(record.msg)
        if record.args:
            redacted = _redact_value(record.args)
            if isinstance(redacted, (tuple, dict)):
                record.args = redacted
        return True


class _InMemoryLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            rendered = self.format(record)
        except Exception:  # logging handler — must never raise (stdlib pattern)
            self.handleError(record)
            return
        entry = LogEntry(level=record.levelno, formatted_text=rendered)
        with _LIVE_LOG_LOCK:
            _LIVE_LOG_ENTRIES.append(entry)


def get_live_log_entries(
    *,
    min_level: int = logging.DEBUG,
    limit: int | None = None,
) -> list[LogEntry]:
    """Return structured log entries, optionally filtered by minimum level."""
    with _LIVE_LOG_LOCK:
        if min_level <= logging.DEBUG:
            entries = list(_LIVE_LOG_ENTRIES)
        else:
            entries = [e for e in _LIVE_LOG_ENTRIES if e.level >= min_level]
    if limit is not None and limit < len(entries):
        return entries[-limit:]
    return entries


def get_live_log_lines(limit: int | None = None) -> list[str]:
    """Backward-compatible: return formatted text strings (all levels)."""
    entries = get_live_log_entries(limit=limit)
    return [e.formatted_text for e in entries]


def get_log_file_path() -> Path:
    return LOG_FILE


def export_log_markdown(path: Path, lines: list[str] | None = None) -> None:
    snapshot = lines if lines is not None else get_live_log_lines()
    generated = datetime.now(tz=UTC).isoformat(timespec="seconds")
    body = [
        "# Atticus Live Log Export",
        "",
        f"- Generated: {generated}",
        f"- Source log file: `{LOG_FILE}`",
        f"- Included lines: {len(snapshot)}",
        "",
        "```text",
        *snapshot,
        "```",
        "",
    ]
    path.write_text("\n".join(body), encoding="utf-8")


# ── Global exception bridges (D121) ──────────────────────────────────────

_bridge_logger: logging.Logger | None = None


def _get_bridge_logger() -> logging.Logger:
    """Lazy-init bridge logger to avoid import-time side effects."""
    global _bridge_logger
    if _bridge_logger is None:
        _bridge_logger = logging.getLogger("workbench.exception_bridge")
    return _bridge_logger


def _sys_excepthook(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb: types.TracebackType | None,
) -> None:
    """sys.excepthook bridge — captures unhandled main-thread exceptions."""
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_tb)
        return
    _get_bridge_logger().critical(
        "Unhandled main-thread exception",
        exc_info=(exc_type, exc_value, exc_tb),
    )


def _threading_excepthook(args: threading.ExceptHookArgs) -> None:
    """threading.excepthook bridge — captures unhandled worker-thread exceptions."""
    if args.exc_type is not None and issubclass(args.exc_type, SystemExit):
        return
    thread_name = args.thread.name if args.thread is not None else "<unknown>"
    _get_bridge_logger().critical(
        "Unhandled exception in thread %s",
        thread_name,
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback),  # type: ignore[arg-type]
    )


def install_exception_bridges() -> None:
    """Install sys.excepthook and threading.excepthook bridges.

    Call once after configure_logging().  Safe to call multiple times.
    """
    sys.excepthook = _sys_excepthook
    threading.excepthook = _threading_excepthook


# ── Logging configuration ────────────────────────────────────────────────


def configure_logging(level: int = logging.INFO) -> None:
    """
    Call once at startup.  Safe to call multiple times (idempotent).
    """
    root = logging.getLogger("workbench")
    if root.handlers:
        return

    root.setLevel(level)
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-8s %(name)s  %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    redact = _RedactingFilter()

    # Rotating file handler
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    fh = logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    fh.setFormatter(fmt)
    fh.addFilter(redact)
    root.addHandler(fh)

    # Stderr handler (warnings and above)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    sh.setLevel(logging.WARNING)
    sh.addFilter(redact)
    root.addHandler(sh)

    # In-memory live log handler
    mh = _InMemoryLogHandler()
    mh.setFormatter(fmt)
    mh.setLevel(level)
    mh.addFilter(redact)
    root.addHandler(mh)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"workbench.{name}")
