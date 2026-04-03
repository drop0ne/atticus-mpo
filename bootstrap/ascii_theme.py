"""
bootstrap/ascii_theme.py
────────────────────────
Retro ASCII themes for the console bootstrap phase.

Three presets targeting pre-1990 terminal aesthetics:
- teleprinter_60s: minimal teletype output
- terminal_70s: structured minicomputer banner (default)
- crt_80s: stylized CRT terminal display
"""
from __future__ import annotations

from typing import Final

LOGOS: Final[dict[str, str]] = {
    "teleprinter_60s": (
        "  ** A T T I C U S **\n"
        "  ===================\n"
    ),
    "terminal_70s": (
        "============================================================\n"
        "                     A T T I C U S\n"
        "============================================================"
    ),
    "crt_80s": (
        "+----------------------------------------------------------+\n"
        "|     _   _____ _____ ___ ____ _   _ ____                  |\n"
        "|    / \\ |_   _|_   _|_ _/ ___| | | / ___|                |\n"
        "|   / _ \\  | |   | |  | | |   | | | \\___ \\                |\n"
        "|  / ___ \\ | |   | |  | | |___| |_| |___) |               |\n"
        "| /_/   \\_\\|_|   |_| |___\\____|\\___/|____/                |\n"
        "|                    ATTICUS                                |\n"
        "+----------------------------------------------------------+"
    ),
}

DEFAULT_THEME: Final[str] = "terminal_70s"


def get_logo(preset: str = DEFAULT_THEME) -> str:
    """Return the ASCII logo for the given theme preset."""
    return LOGOS.get(preset, LOGOS[DEFAULT_THEME])
