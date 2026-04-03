"""tests/test_transcript_export.py — TranscriptExportService unit tests.

Updated D130: Tests match the unified formatter output format.
"""

from __future__ import annotations

from core.types import Role, Speaker, Turn
from services.transcript_export import TranscriptExportService


def _svc() -> TranscriptExportService:
    return TranscriptExportService()


class TestToMarkdown:
    def test_empty_transcript(self) -> None:
        md = _svc().to_markdown([])
        assert "# ATTICUS Transcript" in md
        assert "Transcript:" in md

    def test_user_turn_header(self) -> None:
        turns = [Turn(speaker=Speaker.USER, role=Role.USER, text="hello")]
        md = _svc().to_markdown(turns)
        assert "User:" in md
        assert "hello" in md

    def test_assistant_openai_header(self) -> None:
        turns = [Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="reply")]
        md = _svc().to_markdown(turns)
        assert "Assistant (OpenAI):" in md

    def test_assistant_anthropic_header(self) -> None:
        turns = [Turn(speaker=Speaker.ANTHROPIC, role=Role.ASSISTANT, text="reply")]
        md = _svc().to_markdown(turns)
        assert "Assistant (Anthropic):" in md

    def test_assistant_gemini_header(self) -> None:
        turns = [Turn(speaker=Speaker.GEMINI, role=Role.ASSISTANT, text="reply")]
        md = _svc().to_markdown(turns)
        assert "Assistant (Gemini):" in md

    def test_system_turn_header(self) -> None:
        turns = [Turn(speaker=Speaker.SYSTEM, role=Role.SYSTEM, text="info")]
        md = _svc().to_markdown(turns)
        assert "System:" in md
        assert "info" in md

    def test_plugin_turn_header(self) -> None:
        turns = [Turn(
            speaker=Speaker.PLUGIN,
            role=Role.TOOL_RESULT,
            text="words=42",
            plugin_name="word_count",
        )]
        md = _svc().to_markdown(turns)
        assert "Plugin (word_count):" in md

    def test_plugin_without_name(self) -> None:
        turns = [Turn(speaker=Speaker.PLUGIN, role=Role.TOOL_RESULT, text="output")]
        md = _svc().to_markdown(turns)
        assert "Plugin:" in md
        assert "output" in md

    def test_objective_included_when_provided(self) -> None:
        md = _svc().to_markdown([], objective="Build a widget")
        assert "Objective:" in md
        assert "Build a widget" in md

    def test_objective_omitted_when_empty(self) -> None:
        md = _svc().to_markdown([])
        assert "Objective:" not in md

    def test_multiple_turns_ordering(self) -> None:
        turns = [
            Turn(speaker=Speaker.USER, role=Role.USER, text="first"),
            Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="second"),
            Turn(speaker=Speaker.USER, role=Role.USER, text="third"),
        ]
        md = _svc().to_markdown(turns)
        idx_first = md.index("first")
        idx_second = md.index("second")
        idx_third = md.index("third")
        assert idx_first < idx_second < idx_third

    def test_text_is_stripped(self) -> None:
        turns = [Turn(speaker=Speaker.USER, role=Role.USER, text="  padded  \n ")]
        md = _svc().to_markdown(turns)
        assert "padded" in md
        lines = md.split("\n")
        text_lines = [line for line in lines if "padded" in line]
        assert text_lines[0] == "padded"
