"""
tests/test_provider_contract.py

Sprint B1 -- Unit tests for the canonical Provider Kernel contracts.
"""
from __future__ import annotations

import pytest

from core.provider_contract import (
    FinishReason,
    InferenceControls,
    Message,
    ProviderProfile,
    ProviderRequest,
    ProviderResponse,
    ProviderTelemetry,
    QuantizationClass,
    TaskType,
    WorkloadClass,
)
from core.types import ProviderCapabilities


class TestEnums:
    def test_task_type_values(self) -> None:
        assert set(TaskType) == {
            TaskType.CHAT, TaskType.REASON, TaskType.TOOL_CALL,
            TaskType.EMBED, TaskType.SUMMARIZE, TaskType.ROUTE_VOTE,
        }

    def test_finish_reason_count(self) -> None:
        assert len(FinishReason) == 7

    def test_workload_class_local(self) -> None:
        assert WorkloadClass.LOCAL == "local"

    def test_quantization_class_gguf(self) -> None:
        assert QuantizationClass.GGUF_Q4 == "gguf_q4"


class TestMessage:
    def test_basic(self) -> None:
        m = Message(role="user", content="hello")
        assert m.role == "user"
        assert m.name is None

    def test_frozen(self) -> None:
        m = Message(role="assistant", content="hi")
        with pytest.raises(AttributeError):
            m.content = "changed"  # type: ignore[misc]


class TestInferenceControls:
    def test_defaults(self) -> None:
        ic = InferenceControls()
        assert ic.max_output_tokens == 1200
        assert ic.temperature is None
        assert ic.stop_sequences == ()

    def test_frozen(self) -> None:
        ic = InferenceControls()
        with pytest.raises(AttributeError):
            ic.max_output_tokens = 999  # type: ignore[misc]


class TestProviderRequest:
    def test_defaults(self) -> None:
        req = ProviderRequest()
        assert req.task_type == TaskType.CHAT
        assert req.messages == ()
        assert req.stream is False
        assert req.tools is None
        assert req.output_schema is None
        assert req.memory_context is None

    def test_with_messages(self) -> None:
        msgs = (Message(role="user", content="hi"),)
        req = ProviderRequest(model_id="gpt-4o", messages=msgs, stream=True)
        assert len(req.messages) == 1
        assert req.stream is True

    def test_frozen(self) -> None:
        req = ProviderRequest()
        with pytest.raises(AttributeError):
            req.model_id = "x"  # type: ignore[misc]

    def test_metadata_isolation(self) -> None:
        r1 = ProviderRequest()
        r2 = ProviderRequest()
        assert r1.metadata is not r2.metadata

    def test_reason_task_type(self) -> None:
        req = ProviderRequest(task_type=TaskType.REASON)
        assert req.task_type == "reason"


class TestProviderTelemetry:
    def test_defaults(self) -> None:
        t = ProviderTelemetry()
        assert t.input_tokens == 0
        assert t.finish_reason == FinishReason.UNKNOWN

    def test_with_values(self) -> None:
        t = ProviderTelemetry(input_tokens=100, output_tokens=50, total_tokens=150,
                              finish_reason=FinishReason.STOP)
        assert t.total_tokens == 150


class TestProviderResponse:
    def test_defaults(self) -> None:
        resp = ProviderResponse()
        assert resp.content == ""
        assert resp.success is True
        assert resp.error is None
        assert resp.tool_calls is None

    def test_success(self) -> None:
        resp = ProviderResponse(
            content="Hello!",
            telemetry=ProviderTelemetry(input_tokens=10, output_tokens=3,
                                        finish_reason=FinishReason.STOP),
        )
        assert resp.content == "Hello!"
        assert resp.telemetry.finish_reason == "stop"

    def test_error(self) -> None:
        resp = ProviderResponse(success=False, error="rate_limit")
        assert resp.success is False

    def test_frozen(self) -> None:
        resp = ProviderResponse(content="test")
        with pytest.raises(AttributeError):
            resp.content = "x"  # type: ignore[misc]


class TestExtendedCapabilities:
    def test_backward_compatible(self) -> None:
        cap = ProviderCapabilities()
        assert cap.supports_streaming is True
        assert cap.supports_reasoning is False
        assert cap.local_execution is False

    def test_existing_pattern(self) -> None:
        cap = ProviderCapabilities(supports_streaming=True, supports_json_mode=True)
        assert cap.supports_json_mode is True
        assert cap.supports_reasoning is False

    def test_local_provider(self) -> None:
        cap = ProviderCapabilities(local_execution=True, supports_reasoning=True)
        assert cap.local_execution is True


class TestProviderProfile:
    def test_cloud(self) -> None:
        p = ProviderProfile(profile_id="openai/gpt-4o", provider_id="openai",
                            workload_class=WorkloadClass.FLAGSHIP)
        assert p.local_execution is False
        assert p.quantization is None

    def test_local(self) -> None:
        p = ProviderProfile(profile_id="ollama/gemma-4-27b", provider_id="ollama",
                            local_execution=True, quantization=QuantizationClass.GGUF_Q5,
                            vram_mb_min=16000, prompt_transcoder_id="gemma4",
                            workload_class=WorkloadClass.LOCAL)
        assert p.local_execution is True
        assert p.quantization == "gguf_q5"

    def test_frozen(self) -> None:
        p = ProviderProfile(profile_id="x", provider_id="y")
        with pytest.raises(AttributeError):
            p.profile_id = "z"  # type: ignore[misc]

    def test_defaults(self) -> None:
        p = ProviderProfile(profile_id="x", provider_id="y")
        assert p.supports_streaming is True
        assert p.supports_tools is False
        assert p.workload_class == WorkloadClass.BALANCED
