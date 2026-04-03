from __future__ import annotations

import datetime
import platform
import re
from collections.abc import Callable
from typing import Any

from core.logging_config import get_logger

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

    def get_clipboard() -> str:
        if clipboard_text is not None:
            return clipboard_text if clipboard_text else "[Clipboard Empty]"
        if root_window is None:
            return "[Clipboard Empty]"
        try:
            value = root_window.clipboard_get()
        except Exception:  # Tkinter clipboard — TclError or OS-level; must not crash template expansion (DEBT-02: Tkinter boundary)
            log.debug("Clipboard access failed in template expansion", exc_info=True)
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
            log.debug("Template resolver failed for tag '%s'", tag, exc_info=True)
            return f"[Error resolving {{ {tag} }}]"

    return _TAG_PATTERN.sub(match_replacer, text)
