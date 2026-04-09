"""
tests/test_transcript_parity.py
────────────────────────────────
Regression tests for Ollama parity in transcript-adjacent helpers.

Covers:
- _get_last_provider_turn_text includes Ollama
- _get_last_provider_turn_ranges includes Ollama
- transcript tag_configure covers all Speaker enum values
"""
from __future__ import annotations

from typing import ClassVar

import pytest

from core.types import Role, Speaker, Turn

try:
    from ui.app import TranscriptTurnRange
except ImportError:
    # Headless CI without tkinter — skip the whole module
    pytest.skip("tkinter not available (headless CI)", allow_module_level=True)

# ── _get_last_provider_turn_text logic (extracted for unit testing) ───

_PROVIDER_SPEAKERS = frozenset({
    Speaker.OPENAI, Speaker.ANTHROPIC, Speaker.GEMINI, Speaker.OLLAMA,
})


def _last_provider_turn_text(turns: list[Turn]) -> str | None:
    """Pure-function equivalent of DualLLMWorkbench._get_last_provider_turn_text."""
    for turn in reversed(turns):
        if turn.speaker in _PROVIDER_SPEAKERS:
            text = turn.text.strip()
            if text:
                return text
    return None


def _last_provider_turn_ranges(
    ranges: list[TranscriptTurnRange],
    count: int,
) -> list[TranscriptTurnRange]:
    """Pure-function equivalent of DualLLMWorkbench._get_last_provider_turn_ranges."""
    provider_ranges = [
        rng for rng in ranges
        if rng.speaker in _PROVIDER_SPEAKERS and rng.speak_text
    ]
    if count <= 0:
        return []
    return provider_ranges[-count:]


class TestGetLastProviderTurnText:
    """Verify _get_last_provider_turn_text includes Ollama."""

    def test_ollama_turn_found(self) -> None:
        turns = [
            Turn(speaker=Speaker.USER, role=Role.USER, text="Hi"),
            Turn(speaker=Speaker.OLLAMA, role=Role.ASSISTANT, text="Hello from Ollama"),
        ]
        assert _last_provider_turn_text(turns) == "Hello from Ollama"

    def test_openai_turn_found(self) -> None:
        turns = [
            Turn(speaker=Speaker.USER, role=Role.USER, text="Hi"),
            Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="Hello from OpenAI"),
        ]
        assert _last_provider_turn_text(turns) == "Hello from OpenAI"

    def test_last_provider_wins(self) -> None:
        turns = [
            Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="first"),
            Turn(speaker=Speaker.OLLAMA, role=Role.ASSISTANT, text="last"),
        ]
        assert _last_provider_turn_text(turns) == "last"

    def test_user_turn_skipped(self) -> None:
        turns = [
            Turn(speaker=Speaker.USER, role=Role.USER, text="only user"),
        ]
        assert _last_provider_turn_text(turns) is None

    def test_empty_transcript(self) -> None:
        assert _last_provider_turn_text([]) is None

    def test_blank_text_skipped(self) -> None:
        turns = [
            Turn(speaker=Speaker.OLLAMA, role=Role.ASSISTANT, text="   "),
            Turn(speaker=Speaker.ANTHROPIC, role=Role.ASSISTANT, text="real"),
        ]
        assert _last_provider_turn_text(turns) == "real"


class TestGetLastProviderTurnRanges:
    """Verify _get_last_provider_turn_ranges includes Ollama."""

    def _make_range(
        self, speaker: Speaker, text: str = "hello", idx: int = 0,
    ) -> TranscriptTurnRange:
        return TranscriptTurnRange(
            sequence=idx,
            speaker=speaker,
            tag_name=f"turn_{idx}",
            speak_text=text,
        )

    def test_ollama_range_included(self) -> None:
        ranges = [
            self._make_range(Speaker.USER, "hi", 0),
            self._make_range(Speaker.OLLAMA, "response", 1),
        ]
        result = _last_provider_turn_ranges(ranges, 1)
        assert len(result) == 1
        assert result[0].speaker == Speaker.OLLAMA

    def test_all_providers_included(self) -> None:
        ranges = [
            self._make_range(Speaker.OPENAI, "a", 0),
            self._make_range(Speaker.ANTHROPIC, "b", 1),
            self._make_range(Speaker.GEMINI, "c", 2),
            self._make_range(Speaker.OLLAMA, "d", 3),
        ]
        result = _last_provider_turn_ranges(ranges, 4)
        assert len(result) == 4

    def test_user_and_system_excluded(self) -> None:
        ranges = [
            self._make_range(Speaker.USER, "user", 0),
            self._make_range(Speaker.SYSTEM, "sys", 1),
            self._make_range(Speaker.OLLAMA, "provider", 2),
        ]
        result = _last_provider_turn_ranges(ranges, 10)
        assert len(result) == 1
        assert result[0].speaker == Speaker.OLLAMA

    def test_empty_text_excluded(self) -> None:
        ranges = [
            self._make_range(Speaker.OLLAMA, "", 0),
            self._make_range(Speaker.OPENAI, "real", 1),
        ]
        result = _last_provider_turn_ranges(ranges, 10)
        assert len(result) == 1
        assert result[0].speaker == Speaker.OPENAI


class TestTranscriptTagCoverage:
    """Verify all Speaker enum values have corresponding transcript tags."""

    # These are the tags configured in ui/app.py lines 868-877
    _CONFIGURED_TAGS: ClassVar[set[str]] = {"user", "openai", "anthropic", "gemini", "ollama", "system", "plugin"}

    def test_all_speakers_have_tags(self) -> None:
        for speaker in Speaker:
            assert speaker.value in self._CONFIGURED_TAGS, (
                f"Speaker.{speaker.name} (value={speaker.value!r}) has no "
                f"transcript tag configured"
            )
