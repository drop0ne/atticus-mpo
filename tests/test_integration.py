"""Integration-style tests for auto-bridge orchestration."""
from __future__ import annotations

import queue
import threading
import time
from pathlib import Path

import pytest

from core.types import ProgramSettings, ProviderName, SecretStr
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.viewmodel import WorkbenchViewModel
from tests.fakes import FakeProvider


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    db = SqliteStore(tmp_path / "integration.db")
    db.open()
    yield db
    db.close()


@pytest.fixture
def svc(store: SqliteStore) -> ConversationService:
    return ConversationService(store)


def _await_terminal_message(result_queue: queue.Queue[object], timeout: float = 2.0) -> object:
    deadline = time.time() + timeout
    terminal: object | None = None
    while time.time() < deadline:
        try:
            msg = result_queue.get(timeout=0.05)
        except queue.Empty:
            continue
        if msg["type"] == "stream_chunk":
            continue
        terminal = msg
        break
    if terminal is None:
        raise AssertionError("timed out waiting for terminal worker message")
    return terminal


def _make_config(*, stream: bool = False) -> ProgramSettings:
    return ProgramSettings(
        openai_key=SecretStr("openai-key"),
        anthropic_key=SecretStr("anthropic-key"),
        stream=stream,
        stop_phrase="[[STOP]]",
        starter_provider=ProviderName.OPENAI,
    )


def test_auto_bridge_alternates_providers(monkeypatch: pytest.MonkeyPatch, svc: ConversationService, store: SqliteStore) -> None:
    svc.new_session("integration")
    vm = WorkbenchViewModel(config=_make_config(stream=False))
    vm.start_auto_bridge(4)

    provider_map = {
        ProviderName.OPENAI: FakeProvider("openai"),
        ProviderName.ANTHROPIC: FakeProvider("anthropic"),
    }
    monkeypatch.setattr(
        "services.conversation_service.create_provider",
        lambda _api_key, model_option, **_kw: provider_map[model_option.provider],
    )

    result_queue: queue.Queue[object] = queue.Queue()
    provider = svc.next_bridge_provider(vm.config.starter_provider)
    seen: list[ProviderName] = []

    while True:
        vm.begin_request(provider)
        svc.request_turn(provider, vm.config, result_queue)
        msg = _await_terminal_message(result_queue)
        assert msg["type"] == "result"
        seen.append(msg["provider"])
        svc.commit_result_turn(msg["provider"], msg["text"], msg["token_count"])
        decision = vm.on_provider_success(msg["provider"], msg["text"], msg["token_count"], vm.config.stop_phrase)
        if not decision.continue_auto or decision.next_provider is None:
            break
        provider = decision.next_provider

    assert seen == [
        ProviderName.OPENAI,
        ProviderName.ANTHROPIC,
        ProviderName.OPENAI,
        ProviderName.ANTHROPIC,
    ]
    assistant_speakers = [turn.speaker.value for turn in svc.get_transcript()]
    assert assistant_speakers == ["openai", "anthropic", "openai", "anthropic"]


def test_auto_bridge_stops_on_phrase(monkeypatch: pytest.MonkeyPatch, svc: ConversationService) -> None:
    svc.new_session("stop-phrase")
    vm = WorkbenchViewModel(config=_make_config(stream=False))
    vm.start_auto_bridge(5)

    provider_map = {
        ProviderName.OPENAI: FakeProvider("openai", stop_on_call=2),
        ProviderName.ANTHROPIC: FakeProvider("anthropic"),
    }
    monkeypatch.setattr(
        "services.conversation_service.create_provider",
        lambda _api_key, model_option, **_kw: provider_map[model_option.provider],
    )

    result_queue: queue.Queue[object] = queue.Queue()
    provider = svc.next_bridge_provider(vm.config.starter_provider)
    turns_run = 0

    while True:
        turns_run += 1
        vm.begin_request(provider)
        svc.request_turn(provider, vm.config, result_queue)
        msg = _await_terminal_message(result_queue)
        assert msg["type"] == "result"
        svc.commit_result_turn(msg["provider"], msg["text"], msg["token_count"])
        decision = vm.on_provider_success(msg["provider"], msg["text"], msg["token_count"], vm.config.stop_phrase)
        if not decision.continue_auto or decision.next_provider is None:
            break
        provider = decision.next_provider

    assert turns_run == 3
    assert vm.status.startswith("Stop phrase")
    assert vm.auto_running is False
    assert len(svc.get_transcript()) == 3


def test_cancellation_mid_bridge(monkeypatch: pytest.MonkeyPatch, svc: ConversationService) -> None:
    svc.new_session("cancel")
    vm = WorkbenchViewModel(config=_make_config(stream=False))
    vm.start_auto_bridge(4)

    provider_map = {
        ProviderName.OPENAI: FakeProvider("openai", stream_delay=0.03, chunk_size=2),
        ProviderName.ANTHROPIC: FakeProvider("anthropic"),
    }
    monkeypatch.setattr(
        "services.conversation_service.create_provider",
        lambda _api_key, model_option, **_kw: provider_map[model_option.provider],
    )

    result_queue: queue.Queue[object] = queue.Queue()
    provider = svc.next_bridge_provider(vm.config.starter_provider)

    for _ in range(2):
        vm.begin_request(provider)
        svc.request_turn(provider, vm.config, result_queue)
        msg = _await_terminal_message(result_queue)
        assert msg["type"] == "result"
        svc.commit_result_turn(msg["provider"], msg["text"], msg["token_count"])
        decision = vm.on_provider_success(msg["provider"], msg["text"], msg["token_count"], vm.config.stop_phrase)
        assert decision.continue_auto is True
        assert decision.next_provider is not None
        provider = decision.next_provider

    stream_cfg = _make_config(stream=True)
    vm.begin_request(provider)
    svc.request_turn(provider, stream_cfg, result_queue)

    stopper = threading.Thread(target=lambda: (time.sleep(0.05), svc.stop(), vm.on_stop_requested()), daemon=True)
    stopper.start()
    msg = _await_terminal_message(result_queue, timeout=3.0)
    stopper.join(timeout=1.0)

    assert msg["type"] == "stream_done"
    assert svc.busy is False
    assert vm.auto_running is False
    assert vm.stop_requested is False or vm.status in {"Stopped.", f"✓ {provider.value} — {msg['token_count']} tokens"}
