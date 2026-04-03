"""
bootstrap/console_renderer.py
─────────────────────────────
Native console UX for the bootstrap phase.

Renders ASCII branding, version info, step progress, failure summaries,
and the operator ready gate to stdout.  All content mirrors structured
log events emitted by the BootstrapController — the logger remains
authoritative; this renderer is a presentation-only mirror.
"""
from __future__ import annotations

import sys
from typing import Final

from bootstrap.ascii_theme import get_logo
from core.types import APP_VERSION, FRAMEWORK_VERSION

_SEPARATOR: Final[str] = "=" * 60


class ConsoleRenderer:
    """Render bootstrap progress to the native console."""

    def __init__(self, theme: str = "terminal_70s") -> None:
        self.theme = theme
        print(get_logo(self.theme))
        print(f"Version:   {APP_VERSION}")
        print(f"Framework: {FRAMEWORK_VERSION}")
        print()

    def render_step(self, state: str, msg: str) -> None:
        """Print active steps cleanly to the console.

        Only START and WAIT states are printed to avoid spamming the
        console with PASS confirmations that the operator doesn't need.
        """
        if state.endswith("_START") or state == "READY_WAIT":
            print(f"> {msg}")

    def render_failure(self, state: str, msg: str) -> None:
        """Render a prominent failure block."""
        print()
        print(_SEPARATOR)
        print("             BOOT FAILED")
        print(_SEPARATOR)
        print(f"Step:   {state}")
        print(f"Reason: {msg}")
        print()
        print("See live log for details.")
        print(_SEPARATOR)
        print()

    def wait_for_user(self) -> None:
        """Block until the operator presses Enter to continue."""
        print()
        print("Press Enter to continue...")
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            sys.exit(0)

    def wait_on_failure(self) -> None:
        """Block on failure so the operator can read the error."""
        print()
        print("Press Enter to exit...")
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            sys.exit(1)
