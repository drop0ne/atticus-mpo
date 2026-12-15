"""Legacy Send to Main Chat must not broaden an explicit selection."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("tkinter")
from tkinter import TclError

from ui.worker_window import WorkerWindow

FULL = "full response, including private remainder"


def send(selection):
    notify = Mock()
    view = SimpleNamespace(
        _session=SimpleNamespace(session_id="run"), _transcript=Mock(),
        _last_assistant_turn=FULL, _on_send_to_main=notify,
    )
    if selection is None:
        view._transcript.get.side_effect = TclError("no selection")
    else:
        view._transcript.get.return_value = selection
    WorkerWindow._on_send_to_main_chat(view)
    return notify


def test_tk_selected_passage_preserves_exact_characters():
    passage = " \t🌲 alpha\r\n\r\nbeta\n\n\t "
    send(passage).assert_called_once_with("run", passage)


def test_tk_whitespace_selection_does_not_send_full_response():
    send(" \t\r\n ").assert_not_called()


def test_tk_absent_selection_keeps_full_response_fallback():
    send(None).assert_called_once_with("run", FULL)
