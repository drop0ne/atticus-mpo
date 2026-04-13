"""tests/test_provider_contracts.py — Patch 5/6 provider contract types."""
from __future__ import annotations

import threading

import pytest

from core.types import ProviderConfig, Turn, Role, Speaker
from providers.base import BaseProvider
from providers.contracts import (
    ModelProfile,
    ProviderFeatures,
    ProviderResult,
    TaskPacket,
)


class TestProviderFeatures:
    def test_defaults(self) -> None:
        f = ProviderFeatures()
        assert f.streaming is True
        assert f.system_messages is True
        assert f.tools is False
        assert f.local_execution is False

    def test_frozen(self) -> None:
        f = ProviderFeatures()
        with pytest.raises(AttributeError):
            f.streaming = False  # type: ignore[misc]


class TestModelProfile:
    def test_construction(self) -> None:
        f = ProviderFeatures(local_execution=True)
        p = ModelProfile(
            provider_id="ollama",
            model_id="gemma4:27b",
            display_name="Gemma 4 27B",
            features=f,
            context_window=128_000,
            tags=("local", "reasoning"),
        )
        assert p.provider_id == "ollama"
        assert p.features.local_execution is True
        assert "local" in p.tags

    def test_frozen(self) -> None:
        p = ModelProfile(
            provider_id="openai",
            model_id="gpt-5.4",
            display_name="GPT 5.4",
            features=ProviderFeatures(),
        )
        with pytest.raises(AttributeError):
            p.model_id = "other"  # type: ignore[misc]


class TestTaskPacket:
    def test_minimal_construction(self) -> None:
        packet = TaskPacket(
            system_prompt="You are a test assistant.",
            transcript=(),
            objective="Test objective.",
            max_output_tokens=1200,
            context_turns=20,
            provider_config=ProviderConfig(),
        )
        assert packet.stream is False
        assert packet.metadata == {}
        assert packet.transcript == ()

    def test_with_turns(self) -> None:
        t = Turn(speaker=Speaker.USER, role=Role.USER, text="hello")
        packet = TaskPacket(
            system_prompt="sys",
            transcript=(t,),
            objective="obj",
            max_output_tokens=500,
            context_turns=10,
            provider_config=ProviderConfig(),
        )
        assert len(packet.transcript) == 1
        assert packet.transcript[0].text == "hello"

    def test_frozen(self) -> None:
        packet = TaskPacket(
            system_prompt="sys",
            transcript=(),
            objective="obj",
            max_output_tokens=500,
            context_turns=10,
            provider_config=ProviderConfig(),
        )
        with pytest.raises(AttributeError):
            packet.system_prompt = "new"  # type: ignore[misc]


class TestProviderResult:
    def test_success(self) -> None:
        r = ProviderResult(text="hello world", output_tokens=10)
        assert r.text == "hello world"
        assert r.input_tokens is None
        assert r.finish_reason is None

    def test_with_all_fields(self) -> None:
        r = ProviderResult(
            text="response",
            output_tokens=50,
            input_tokens=100,
            finish_reason="stop",
        )
        assert r.input_tokens == 100
        assert r.finish_reason == "stop"

    def test_frozen(self) -> None:
        r = ProviderResult(text="t", output_tokens=1)
        with pytest.raises(AttributeError):
            r.text = "new"  # type: ignore[misc]


# ── Patch 6: BaseProvider packet methods ──────────────────────────────────


class TestBaseProviderPacketMethods:
    """execute_packet and execute_packet_stream must raise
    NotImplementedError on any subclass that hasn't overridden them."""

    def _make_stub_provider(self) -> BaseProvider:
        """Minimal concrete subclass implementing only the legacy API."""

        class StubProvider(BaseProvider):
            def generate(self, **kw: object) -> tuple[str, int]:
                return ("stub", 1)

            def generate_stream(self, **kw: object) -> None:
                pass

        return StubProvider("fake-key")

    def test_execute_packet_raises(self) -> None:
        provider = self._make_stub_provider()
        packet = TaskPacket(
            system_prompt="sys",
            transcript=(),
            objective="obj",
            max_output_tokens=500,
            context_turns=10,
            provider_config=ProviderConfig(),
        )
        with pytest.raises(NotImplementedError, match="execute_packet"):
            provider.execute_packet(packet)

    def test_execute_packet_stream_raises(self) -> None:
        provider = self._make_stub_provider()
        packet = TaskPacket(
            system_prompt="sys",
            transcript=(),
            objective="obj",
            max_output_tokens=500,
            context_turns=10,
            provider_config=ProviderConfig(),
        )
        with pytest.raises(NotImplementedError, match="execute_packet_stream"):
            provider.execute_packet_stream(
                packet, lambda t: None, lambda t, n: None, threading.Event(),
            )
