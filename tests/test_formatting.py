"""
tests/test_formatting.py
─────────────────────────
Regression tests for transcript formatting:
- Speaker label coverage (all Speaker enum values)
- Ollama speaker header
- Internal visibility filtering
"""
from __future__ import annotations

import pytest

from core.types import Role, Speaker, Turn
from services.formatting import (
    format_transcript,
    format_transcript_turn,
    format_turn_header,
)


class TestFormatTurnHeader:
    """Verify format_turn_header produces correct headers for every Speaker."""

    @pytest.mark.parametrize(
        ("speaker", "expected"),
        [
            (Speaker.USER, "User:"),
            (Speaker.OPENAI, "Assistant (OpenAI):"),
            (Speaker.ANTHROPIC, "Assistant (Anthropic):"),
            (Speaker.GEMINI, "Assistant (Gemini):"),
            (Speaker.OLLAMA, "Assistant (Ollama):"),
            (Speaker.SYSTEM, "System:"),
            (Speaker.PLUGIN, "Plugin:"),
        ],
    )
    def test_all_speakers_have_labels(self, speaker: Speaker, expected: str) -> None:
        turn = Turn(speaker=speaker, role=Role.ASSISTANT, text="hello")
        assert format_turn_header(turn) == expected

    def test_plugin_with_name(self) -> None:
        turn = Turn(
            speaker=Speaker.PLUGIN,
            role=Role.ASSISTANT,
            text="result",
            plugin_name="word_count",
        )
        assert format_turn_header(turn) == "Plugin (word_count):"

    def test_ollama_header_regression(self) -> None:
        """Regression: Ollama must render as 'Assistant (Ollama):' not 'Ollama:'."""
        turn = Turn(speaker=Speaker.OLLAMA, role=Role.ASSISTANT, text="hi")
        header = format_turn_header(turn)
        assert header == "Assistant (Ollama):"
        assert header != "Ollama:"


class TestFormatTranscript:
    """Verify format_transcript filters internal turns correctly."""

    def _make_turn(
        self,
        speaker: Speaker = Speaker.USER,
        text: str = "hello",
        visibility: str = "user",
    ) -> Turn:
        return Turn(speaker=speaker, role=Role.USER, text=text, visibility=visibility)

    def test_internal_turns_hidden_by_default(self) -> None:
        turns = [
            self._make_turn(text="visible"),
            self._make_turn(text="secret", visibility="internal"),
            self._make_turn(text="also visible"),
        ]
        output = format_transcript(turns)
        assert "visible" in output
        assert "also visible" in output
        assert "secret" not in output

    def test_internal_turns_shown_when_requested(self) -> None:
        turns = [
            self._make_turn(text="visible"),
            self._make_turn(text="secret", visibility="internal"),
        ]
        output = format_transcript(turns, include_internal=True)
        assert "visible" in output
        assert "secret" in output

    def test_empty_transcript(self) -> None:
        assert format_transcript([]) == ""

    def test_turn_spacing(self) -> None:
        """Turns should be separated by blank lines."""
        turns = [
            self._make_turn(text="first"),
            self._make_turn(speaker=Speaker.OPENAI, text="second"),
        ]
        output = format_transcript(turns)
        # Two turns separated by a blank line
        assert "\n\n" in output


class TestFormatTranscriptTurn:
    """Verify single-turn formatting."""

    def test_basic_format(self) -> None:
        turn = Turn(speaker=Speaker.USER, role=Role.USER, text="hello world")
        result = format_transcript_turn(turn)
        assert result.startswith("User:\n")
        assert "hello world" in result

    def test_ollama_turn(self) -> None:
        turn = Turn(speaker=Speaker.OLLAMA, role=Role.ASSISTANT, text="response")
        result = format_transcript_turn(turn)
        assert result.startswith("Assistant (Ollama):\n")
        assert "response" in result
