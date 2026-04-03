"""
platform_support/windows_console.py
────────────────────────────────────
Safe encapsulation for Windows console manipulation.

Uses ctypes to get the console window handle and show/hide it.
No-ops gracefully on non-Windows platforms or when the console
handle is unavailable (e.g. pythonw.exe).
"""
from __future__ import annotations

import logging
import sys

log = logging.getLogger("platform_support.windows_console")


def hide_console() -> None:
    """Hide the Windows console window.

    No-op on non-Windows platforms.  Logs a warning and continues
    if the hide operation fails — never hard-crashes.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes

        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)
        else:
            log.warning("BOOT.CONSOLE_HIDE_WARN: No console window handle available")
    except Exception as e:  # ctypes FFI boundary — can raise arbitrary OS errors
        log.warning("BOOT.CONSOLE_HIDE_WARN: Failed to hide Windows console: %s", e)


def show_console() -> None:
    """Show the Windows console window.

    No-op on non-Windows platforms.  Provided for symmetry and
    potential future use in failure recovery paths.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes

        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 5)
    except Exception as e:  # ctypes FFI boundary — can raise arbitrary OS errors
        log.warning("Failed to show Windows console: %s", e)
