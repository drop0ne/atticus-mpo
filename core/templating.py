from __future__ import annotations

import datetime
import platform
import re
from collections.abc import Callable
from typing import Any

from core.logging_config import get_logger
from core.trace_context import trace_fields

log = get_logger("templating")

_TAG_PATTERN = re.compile(r"\{\{(.*?)\}\}")


def resolve_prompt_variables(
    text: str,
    root_window: Any = None,
    *,
    clipboard_text: str | None = None,
) -> str:
    """Replace ``{{tags}}`` in prompt text with dynamic system values.

    ``clipboard_text`` exists so background worker threads can resolve
    ``{{clipboard}}`` from a main-thread snapshot without calling Tk APIs
    off the UI thread. When both ``clipboard_text`` and ``root_window`` are
    unavailable, ``{{clipboard}}`` resolves to ``[Clipboard Empty]``.

    ``root_window`` accepts any object with a ``clipboard_get()`` method
    (typically ``tk.Tk`` or ``tk.Toplevel``).  The tkinter import is NOT
    required at module level so this module remains usable in headless /
    CI environments.
    """
    if not text or "{{" not in text:
        return text
    tags_found = _TAG_PATTERN.findall(text)
    log.debug("resolve_prompt_variables: tags=%s  %s", [t.strip().lower() for t in tags_found], trace_fields())

    def get_clipboard() -> str:
        if clipboard_text is not None:
            return clipboard_text if clipboard_text else "[Clipboard Empty]"
        if root_window is None:
            return "[Clipboard Empty]"
        try:
            value = root_window.clipboard_get()
        except Exception:  # Tkinter clipboard — TclError or OS-level; must not crash template expansion (DEBT-02: Tkinter boundary)
            log.debug("Clipboard access failed in template expansion  %s", trace_fields(), exc_info=True)
            return "[Clipboard Empty]"
        if not isinstance(value, str) or not value:
            return "[Clipboard Empty]"
        return value

    replacements: dict[str, Callable[[], str]] = {
        "date": lambda: datetime.datetime.now().strftime("%Y-%m-%d"),
        "time": lambda: datetime.datetime.now().strftime("%H:%M:%S"),
        "os": lambda: platform.system(),
        "clipboard": get_clipboard,
    }

    def match_replacer(match: re.Match[str]) -> str:
        tag = match.group(1).strip().lower()
        resolver = replacements.get(tag)
        if resolver is None:
            return match.group(0)
        try:
            return str(resolver())
        except Exception:  # resolver is plugin-like — must not crash template expansion (DEBT-02: callback boundary)
            log.debug("Template resolver failed for tag '%s'  %s", tag, trace_fields(), exc_info=True)
            return f"[Error resolving {{ {tag} }}]"

    return _TAG_PATTERN.sub(match_replacer, text)
