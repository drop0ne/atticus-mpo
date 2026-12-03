"""Exercise the native Auto action through the real worker, wire builders and SQLite."""
from __future__ import annotations

import os
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication

from core.types import ProgramSettings, ProviderName, Role, SecretStr, Speaker, Turn
from persistence.sqlite_store import SqliteStore
from ui.qt_workbench import QtWorkbench


def test_native_action_rotates_distinct_wire_requests_and_reopens(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    calls = []

    def openai_create(**request):
        calls.append(("openai", request))
        choice = SimpleNamespace(message=SimpleNamespace(content="openai-response"), finish_reason="stop")
        return SimpleNamespace(choices=[choice], usage=SimpleNamespace(prompt_tokens=3, completion_tokens=2))

    def anthropic_create(**request):
        calls.append(("anthropic", request))
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="anthropic-response")],
            usage=SimpleNamespace(input_tokens=5, output_tokens=4), stop_reason="end_turn",
        )

    def local_post(url, *, json, timeout):
        calls.append(("ollama", json))
        response = Mock()
        response.json.return_value = {
            "message": {"content": "ollama-response"}, "done": True,
            "eval_count": 7, "prompt_eval_count": 6, "done_reason": "stop",
        }
        return response

    openai = Mock()
    openai.return_value.chat.completions.create.side_effect = openai_create
    anthropic = Mock()
    anthropic.return_value.messages.create.side_effect = anthropic_create
    monkeypatch.setattr("providers.openai_provider.OpenAI", openai)
    monkeypatch.setattr("providers.anthropic_provider.anthropic.Anthropic", anthropic)
    monkeypatch.setattr("providers.ollama_provider.httpx.post", local_post)

    order = ("ollama", "anthropic", "openai")
    settings = ProgramSettings(
        enabled_providers=order, participant_order=order, starter_provider=ProviderName.ANTHROPIC,
        openai_key=SecretStr("fixture"), anthropic_key=SecretStr("fixture"),
        ollama_model="gemma3:2b", max_bridge_turns=4, stream=False,
        openai_system_prompt="Instruction OAI", anthropic_system_prompt="Instruction ANT",
        ollama_system_prompt="Instruction OLL",
    )
    path = tmp_path / "auto.db"
    with SqliteStore(path) as store:
        sid = store.new_session("Duplicated title", "Review draft")
        store.append_turn(sid, Turn(Speaker.GEMINI, Role.ASSISTANT, "committed-before-auto"))
        window = QtWorkbench(store, settings)
        try:
            window.pane.composer.setPlainText("new-operator-draft")
            window.commands["turn.auto"].trigger()
            deadline = time.monotonic() + 8
            while window.turns.busy and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.002)
            assert not window.turns.busy
            assert [provider for provider, _ in calls] == ["anthropic", "openai", "ollama", "anthropic"], (
                window.statusBar().currentMessage()
            )
        finally:
            window.close()

    instructions = {"openai": "OAI", "ollama": "OLL", "anthropic": "ANT"}
    for i, (provider, request) in enumerate(calls):
        messages = request["messages"]
        prompt = request.get("system", messages[0]["content"])
        assert f"Instruction {instructions[provider]}" in prompt
        assert request["model"] == settings.model_for(ProviderName(provider))
        wire = "\n".join(m["content"] for m in messages)
        assert wire.count("committed-before-auto") == wire.count("new-operator-draft") == 1
        for prior, _ in calls[:i]:
            assert wire.count(f"{prior}-response") == 1
            assert f"[{prior}]" in wire
    with SqliteStore(path) as store:
        turns = store.load_turns(sid)
        assert [(turn.speaker.value, turn.text) for turn in turns] == [
            ("gemini", "committed-before-auto"), ("user", "new-operator-draft"),
            *((name, f"{name}-response") for name, _ in calls),
        ]
        session = store.get_session(sid)
        assert session and (session.total_input_tokens, session.total_output_tokens) == (19, 17)
