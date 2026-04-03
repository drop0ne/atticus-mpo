from __future__ import annotations

import logging
from pathlib import Path

from core.logging_config import (
    _LIVE_LOG_ENTRIES,
    _LIVE_LOG_LOCK,
    _InMemoryLogHandler,
    _RedactingFilter,
    export_log_markdown,
    get_live_log_entries,
    get_live_log_lines,
)


def test_redacting_filter_preserves_numeric_args() -> None:
    record = logging.LogRecord(
        name="workbench.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Loaded session %s: %d turns",
        args=("session-id", 22),
        exc_info=None,
    )

    assert _RedactingFilter().filter(record) is True
    assert record.args == ("session-id", 22)


def test_redacting_filter_redacts_only_string_secrets() -> None:
    record = logging.LogRecord(
        name="workbench.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Secret %s count %d",
        args=("sk-test-secret-token-12345678901234567890", 5),
        exc_info=None,
    )

    assert _RedactingFilter().filter(record) is True
    assert record.args[0] == "**REDACTED**"
    assert record.args[1] == 5


def test_in_memory_log_handler_captures_structured_entries() -> None:
    handler = _InMemoryLogHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    with _LIVE_LOG_LOCK:
        _LIVE_LOG_ENTRIES.clear()

    record = logging.LogRecord(
        name="workbench.test",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    handler.emit(record)

    entries = get_live_log_entries()
    assert entries
    assert entries[-1].level == logging.WARNING
    assert entries[-1].formatted_text.endswith("hello world")

    # Backward-compat: get_live_log_lines still works
    lines = get_live_log_lines()
    assert lines
    assert lines[-1].endswith("hello world")


def test_get_live_log_entries_filters_by_level() -> None:
    handler = _InMemoryLogHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    with _LIVE_LOG_LOCK:
        _LIVE_LOG_ENTRIES.clear()

    for level, msg in (
        (logging.DEBUG, "debug msg"),
        (logging.INFO, "info msg"),
        (logging.WARNING, "warn msg"),
        (logging.ERROR, "error msg"),
    ):
        record = logging.LogRecord(
            name="workbench.test", level=level, pathname=__file__,
            lineno=1, msg=msg, args=(), exc_info=None,
        )
        handler.emit(record)

    # All entries
    all_entries = get_live_log_entries()
    assert len(all_entries) == 4

    # Warning and above
    warn_plus = get_live_log_entries(min_level=logging.WARNING)
    assert len(warn_plus) == 2
    assert all(e.level >= logging.WARNING for e in warn_plus)

    # Error only
    errors = get_live_log_entries(min_level=logging.ERROR)
    assert len(errors) == 1
    assert errors[0].level == logging.ERROR


def test_export_log_markdown_writes_markdown_file(tmp_path: Path) -> None:
    target = tmp_path / "live_log.md"
    export_log_markdown(target, lines=["INFO started", "WARNING issue"])
    content = target.read_text(encoding="utf-8")
    assert "# Atticus Live Log Export" in content
    assert "```text" in content
    assert "INFO started" in content
    assert "WARNING issue" in content
