from __future__ import annotations

from core.templating import resolve_prompt_variables


class _ClipboardError(Exception):
    """Simulates tk.TclError for testing without tkinter."""


class DummyRoot:
    def __init__(self, value: str | Exception) -> None:
        self._value = value

    def clipboard_get(self) -> str:
        if isinstance(self._value, Exception):
            raise self._value
        return self._value


def test_returns_input_when_no_tags_present() -> None:
    assert resolve_prompt_variables("plain text") == "plain text"


def test_unknown_tag_is_preserved() -> None:
    assert resolve_prompt_variables("before {{unknown}} after") == "before {{unknown}} after"


def test_clipboard_uses_snapshot_when_provided() -> None:
    text = resolve_prompt_variables("clip={{clipboard}}", clipboard_text="snapshot text")
    assert text == "clip=snapshot text"


def test_clipboard_empty_snapshot_falls_back_cleanly() -> None:
    text = resolve_prompt_variables("clip={{clipboard}}", clipboard_text="")
    assert text == "clip=[Clipboard Empty]"


def test_clipboard_root_falls_back_when_error() -> None:
    text = resolve_prompt_variables(
        "clip={{clipboard}}",
        root_window=DummyRoot(_ClipboardError("no text")),
    )
    assert text == "clip=[Clipboard Empty]"
