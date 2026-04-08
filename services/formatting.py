"""
services/formatting.py
──────────────────────
Unified transcript formatting — single source of truth for all
transcript rendering across main UI, worker window, clipboard,
and export.

D130: Every consumer must use these functions.  No inline formatting
of Turn objects elsewhere in the codebase.

Output format (strict):
    User:
    <message>

    Assistant (OpenAI):
    <message>

Rules:
- One blank line between turns
- No timestamps in formatted output
- No markdown headers (##, ###)
- No inline metadata (session_id, etc.)
- No bold unless part of content
"""
from __future__ import annotations

from collections.abc import Sequence

from core.logging_config import get_logger
from core.types import Speaker, Turn

log = get_logger("formatting")

# Speaker → display name mapping
_SPEAKER_LABELS: dict[Speaker, str] = {
    Speaker.USER: "User",
    Speaker.OPENAI: "Assistant (OpenAI)",
    Speaker.ANTHROPIC: "Assistant (Anthropic)",
    Speaker.GEMINI: "Assistant (Gemini)",
    Speaker.OLLAMA: "Assistant (Ollama)",
    Speaker.SYSTEM: "System",
    Speaker.PLUGIN: "Plugin",
}


def format_turn_header(turn: Turn) -> str:
    """Return the role header line for a single turn.

    Examples:
        "User:"
        "Assistant (OpenAI):"
        "Plugin (word_count):"
        "System:"
    """
    label = _SPEAKER_LABELS.get(turn.speaker, turn.speaker.value.title())

    if turn.speaker == Speaker.PLUGIN and turn.plugin_name:
        label = f"Plugin ({turn.plugin_name})"

    return f"{label}:"


def format_transcript_turn(turn: Turn) -> str:
    """Format a single Turn into the canonical display string.

    Returns:
        Multi-line string with header + content + trailing blank line.
    """
    header = format_turn_header(turn)
    return f"{header}\n{turn.text.strip()}"


def format_transcript(
    turns: Sequence[Turn],
    *,
    include_internal: bool = False,
) -> str:
    """Format a full transcript into a clean, human-readable string.

    When include_internal is False (default), turns with
    visibility="internal" are filtered out.

    Each turn is separated by one blank line.
    """
    lines: list[str] = []
    for turn in turns:
        # Part 2: noise filtering — skip internal turns unless debug mode
        vis = getattr(turn, "visibility", "user")
        if vis == "internal" and not include_internal:
            continue

        lines.append(format_transcript_turn(turn))

    return "\n\n".join(lines)


def format_transcript_markdown(
    turns: Sequence[Turn],
    *,
    objective: str = "",
    include_internal: bool = False,
) -> str:
    """Format transcript for Markdown export (clipboard, file).

    Uses the same canonical turn formatting as display.
    """
    parts: list[str] = ["# ATTICUS Transcript", ""]
    if objective:
        parts.extend(["Objective:", "", objective, ""])
    parts.append("Transcript:")
    parts.append("")

    for turn in turns:
        vis = getattr(turn, "visibility", "user")
        if vis == "internal" and not include_internal:
            continue
        parts.append(format_transcript_turn(turn))
        parts.append("")

    return "\n".join(parts)
