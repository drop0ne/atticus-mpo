"""tests/test_provider_contracts.py — Canonical provider contract types."""
from __future__ import annotations

import threading

import pytest

from core.provider_contract import ProviderResult, TaskPacket
from core.types import ProviderConfig, Role, Speaker, Turn
from providers.base import BaseProvider


class TestTaskPacket:
    def test_minimal_construction(self) -> None:
        packet = TaskPacket(
            system_prompt="You are a test assistant.",
        )
        assert packet.stream is False
        assert packet.metadata == {}
        assert packet.transcript == ()
        assert packet.model_id == ""

    def test_with_model_id(self) -> None:
        packet = TaskPacket(
            system_prompt="sys",
            model_id="gemma3:2b",
        )
        assert packet.model_id == "gemma3:2b"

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


class TestReExportShimCompatibility:
    """providers.contracts re-export shim must resolve to canonical types."""

    def test_task_packet_shim(self) -> None:
        from providers.contracts import TaskPacket as ShimPacket
        assert ShimPacket is TaskPacket

    def test_provider_result_shim(self) -> None:
        from providers.contracts import ProviderResult as ShimResult
        assert ShimResult is ProviderResult


class TestBaseProviderPacketMethods:
    """execute_packet and execute_packet_stream must raise
    NotImplementedError on any subclass that hasn't overridden them."""

    def _make_stub_provider(self) -> BaseProvider:
        class StubProvider(BaseProvider):
            def generate(self, **kw: object) -> tuple[str, int]:
                return ("stub", 1)

            def generate_stream(self, **kw: object) -> None:
                pass

        return StubProvider("fake-key")

    def test_execute_packet_raises(self) -> None:
        provider = self._make_stub_provider()
        packet = TaskPacket(system_prompt="sys")
        with pytest.raises(NotImplementedError, match="execute_packet"):
            provider.execute_packet(packet)

    def test_execute_packet_stream_raises(self) -> None:
        provider = self._make_stub_provider()
        packet = TaskPacket(system_prompt="sys")
        with pytest.raises(NotImplementedError, match="execute_packet_stream"):
            provider.execute_packet_stream(
                packet, lambda t: None, lambda t, n: None, threading.Event(),
            )
