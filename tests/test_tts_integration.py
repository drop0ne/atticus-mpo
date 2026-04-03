"""tests/test_tts_integration.py — TTS UI wiring integration tests (a25.1)."""

from __future__ import annotations

import contextlib
from unittest.mock import MagicMock, PropertyMock

import pytest

from core.types import Role, Speaker, Turn

# ui.app requires tkinter which is unavailable in headless CI environments
tk = pytest.importorskip("tkinter", reason="tkinter required for TTS integration tests")
from ui.app import DualLLMWorkbench  # noqa: E402


def _make_workbench_stub() -> MagicMock:
    """Build a MagicMock that has the attributes and methods a25.1 touches."""
    wb = MagicMock(spec_set=[
        "_svc",
        "_tts_service",
        "_set_status",
        "_dispatch_tts_text",
        "_get_last_provider_turn_text",
        "_get_last_provider_turn_ranges",
        "_set_transcript_highlight",
        "_select_all_transcript_text",
        "_on_tts_event",
        "_apply_tts_spend_estimate",
        "transcript_text",
        "clipboard_clear",
        "clipboard_append",
        "destroy",
        "after_cancel",
        "_loop_engine",
        "_shutdown_flag",
        "_store",
        "_last_run_mode",
        "_transcript_turn_ranges",
        "_copy_transcript_markdown",
    ])
    wb._svc = MagicMock()
    wb._tts_service = MagicMock()
    wb._tts_service.is_available = True
    wb.transcript_text = MagicMock()
    wb._last_run_mode = None
    wb._transcript_turn_ranges = []
    return wb


# ── _get_last_provider_turn_text ─────────────────────────────────────────────


def test_get_last_provider_turn_text_prefers_last_assistant_or_provider() -> None:
    wb = _make_workbench_stub()
    wb._svc.get_transcript.return_value = [
        Turn(speaker=Speaker.USER, role=Role.USER, text="hi"),
        Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="first reply"),
        Turn(speaker=Speaker.ANTHROPIC, role=Role.ASSISTANT, text="second reply"),
    ]

    result = DualLLMWorkbench._get_last_provider_turn_text(wb)

    assert result == "second reply"


def test_get_last_provider_turn_text_accepts_speaker_field() -> None:
    wb = _make_workbench_stub()
    wb._svc.get_transcript.return_value = [
        Turn(speaker=Speaker.GEMINI, role=Role.ASSISTANT, text="gemini says hi"),
    ]

    result = DualLLMWorkbench._get_last_provider_turn_text(wb)

    assert result == "gemini says hi"


def test_get_last_provider_turn_text_ignores_empty_and_user_only() -> None:
    wb = _make_workbench_stub()
    wb._svc.get_transcript.return_value = [
        Turn(speaker=Speaker.USER, role=Role.USER, text="only user"),
        Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="   "),
    ]

    result = DualLLMWorkbench._get_last_provider_turn_text(wb)

    assert result is None


# ── _speak_transcript_selection ──────────────────────────────────────────────


def test_speak_transcript_selection_dispatches_highlighted_text() -> None:
    wb = _make_workbench_stub()
    wb._select_all_transcript_text = MagicMock(return_value="selected text")
    wb._dispatch_tts_text = MagicMock()

    DualLLMWorkbench._speak_transcript_selection(wb)

    wb._dispatch_tts_text.assert_called_once_with("selected text")


def test_speak_transcript_selection_noops_when_transcript_empty() -> None:
    wb = _make_workbench_stub()
    wb._select_all_transcript_text = MagicMock(return_value="")
    wb._dispatch_tts_text = MagicMock()

    DualLLMWorkbench._speak_transcript_selection(wb)

    wb._dispatch_tts_text.assert_not_called()
    wb._set_status.assert_called()


# ── _stop_tts ────────────────────────────────────────────────────────────────


def test_stop_tts_calls_stop() -> None:
    wb = _make_workbench_stub()

    DualLLMWorkbench._stop_tts(wb)

    wb._tts_service.stop.assert_called_once()


# ── _dispatch_tts_text ───────────────────────────────────────────────────────


def test_dispatch_tts_text_noops_for_blank_text() -> None:
    wb = _make_workbench_stub()

    DualLLMWorkbench._dispatch_tts_text(wb, "")

    wb._tts_service.speak_text.assert_not_called()


def test_dispatch_tts_text_noops_when_tts_unavailable() -> None:
    wb = _make_workbench_stub()
    type(wb._tts_service).is_available = PropertyMock(return_value=False)

    DualLLMWorkbench._dispatch_tts_text(wb, "hello")

    wb._tts_service.speak_text.assert_not_called()
    wb._set_status.assert_called()


def test_dispatch_tts_text_calls_speak_text() -> None:
    wb = _make_workbench_stub()

    DualLLMWorkbench._dispatch_tts_text(wb, "hello world")

    wb._tts_service.speak_text.assert_called_once_with("hello world")
    # _set_status is NOT called on the happy path -- status updates are
    # delivered asynchronously via TTSEvent callbacks (D109-D111).


# ── _speak_last_turn ─────────────────────────────────────────────────────────


def test_speak_last_turn_dispatches_last_provider_text() -> None:
    wb = _make_workbench_stub()
    wb._last_run_mode = "manual_provider"
    rng = MagicMock()
    wb._get_last_provider_turn_ranges = MagicMock(return_value=[rng])
    wb._set_transcript_highlight = MagicMock(return_value="answer text")
    wb._dispatch_tts_text = MagicMock()

    DualLLMWorkbench._speak_last_turn(wb)

    wb._get_last_provider_turn_ranges.assert_called_once_with(1)
    wb._dispatch_tts_text.assert_called_once_with("answer text")


def test_speak_last_turn_noops_without_text() -> None:
    wb = _make_workbench_stub()
    wb._get_last_provider_turn_ranges = MagicMock(return_value=[])
    wb._set_transcript_highlight = MagicMock(return_value="")
    wb._dispatch_tts_text = MagicMock()

    DualLLMWorkbench._speak_last_turn(wb)

    wb._dispatch_tts_text.assert_not_called()
    wb._set_status.assert_called()


# ── _shutdown TTS cleanup ────────────────────────────────────────────────────


def test_shutdown_calls_stop_then_shutdown() -> None:
    wb = _make_workbench_stub()
    calls: list[str] = []
    wb._tts_service.stop.side_effect = lambda: calls.append("stop")
    wb._tts_service.shutdown.side_effect = lambda: calls.append("shutdown")

    # Neutralize downstream teardown handles
    wb.destroy = MagicMock()
    wb.after_cancel = MagicMock()
    wb._loop_engine = None

    # Real _shutdown may reference unrelated teardown state —
    # this test verifies only the TTS cleanup prefix.
    with contextlib.suppress(Exception):
        DualLLMWorkbench._shutdown(wb)

    assert calls[:2] == ["stop", "shutdown"]


def test_speak_last_turn_uses_three_turns_for_bridge_auto() -> None:
    wb = _make_workbench_stub()
    wb._last_run_mode = "bridge_auto"
    wb._get_last_provider_turn_ranges = MagicMock(return_value=[MagicMock(), MagicMock(), MagicMock()])
    wb._set_transcript_highlight = MagicMock(return_value="joined")
    wb._dispatch_tts_text = MagicMock()

    DualLLMWorkbench._speak_last_turn(wb)

    wb._get_last_provider_turn_ranges.assert_called_once_with(3)
    wb._dispatch_tts_text.assert_called_once_with("joined")

def test_copy_transcript_selection_aliases_markdown_copy() -> None:
    wb = _make_workbench_stub()
    wb._copy_transcript_markdown = MagicMock()

    DualLLMWorkbench._copy_transcript_selection(wb)

    wb._copy_transcript_markdown.assert_called_once()
