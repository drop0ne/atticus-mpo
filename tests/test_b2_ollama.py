"""
tests/test_b2_ollama.py

Sprint B2 -- Tests for Ollama/Gemma integration.
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from core.provider_contract import Message, ProviderProfile, WorkloadClass
from core.types import (
    ProviderCapabilities, ProviderConfig, ProviderName, Speaker, Turn,
    speaker_for_provider,
)
from providers.base import BaseProvider
from providers.gemma4_profiles import (
    GEMMA4_26B, GEMMA4_31B, GEMMA4_E2B, GEMMA4_E4B,
    GEMMA4_MODEL_TAGS, GEMMA4_PROFILES,
)
from providers.ollama_provider import OllamaProvider
from providers.prompt_transcoder import (
    Gemma4Transcoder, PassthroughTranscoder, get_transcoder,
)
from providers.registry import PROVIDER_CAPABILITIES, get_capabilities


class TestOllamaRegistration:
    def test_provider_name_exists(self) -> None:
        assert ProviderName.OLLAMA == "ollama"

    def test_speaker_exists(self) -> None:
        assert Speaker.OLLAMA == "ollama"

    def test_speaker_for_provider_maps_ollama(self) -> None:
        assert speaker_for_provider(ProviderName.OLLAMA) == Speaker.OLLAMA

    def test_capabilities_registered(self) -> None:
        caps = get_capabilities(ProviderName.OLLAMA)
        assert caps.supports_streaming is True
        assert caps.local_execution is True

    def test_ollama_in_capability_dict(self) -> None:
        assert ProviderName.OLLAMA in PROVIDER_CAPABILITIES


class TestGemma4Profiles:
    def test_profile_count(self) -> None:
        assert len(GEMMA4_PROFILES) == 4

    def test_all_are_provider_profiles(self) -> None:
        for p in GEMMA4_PROFILES:
            assert isinstance(p, ProviderProfile)

    def test_all_local_execution(self) -> None:
        for p in GEMMA4_PROFILES:
            assert p.local_execution is True

    def test_all_provider_id_ollama(self) -> None:
        for p in GEMMA4_PROFILES:
            assert p.provider_id == "ollama"

    def test_all_model_family_gemma4(self) -> None:
        for p in GEMMA4_PROFILES:
            assert p.model_family == "gemma4"

    def test_profile_ids(self) -> None:
        ids = {p.profile_id for p in GEMMA4_PROFILES}
        assert ids == {"ollama/gemma4-e2b", "ollama/gemma4-e4b",
                       "ollama/gemma4-26b", "ollama/gemma4-31b"}

    def test_e2b_fast_workload(self) -> None:
        assert GEMMA4_E2B.workload_class == WorkloadClass.FAST

    def test_31b_long_context(self) -> None:
        assert GEMMA4_31B.supports_long_context is True
        assert GEMMA4_31B.context_window == 128_000

    def test_model_tags_present(self) -> None:
        assert len(GEMMA4_MODEL_TAGS) == 4

    def test_transcoder_id_set(self) -> None:
        for p in GEMMA4_PROFILES:
            assert p.prompt_transcoder_id == "gemma4"


class TestOllamaAdapterShape:
    def test_is_base_provider(self) -> None:
        provider = OllamaProvider("http://localhost:11434")
        assert isinstance(provider, BaseProvider)

    def test_endpoint_stored(self) -> None:
        provider = OllamaProvider("http://myhost:11434")
        assert provider._endpoint == "http://myhost:11434"

    def test_endpoint_strips_trailing_slash(self) -> None:
        provider = OllamaProvider("http://localhost:11434/")
        assert provider._endpoint == "http://localhost:11434"

    @patch("providers.ollama_provider.httpx.post")
    def test_generate_returns_tuple(self, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "message": {"content": "Hello from Ollama"},
            "eval_count": 5, "prompt_eval_count": 10, "done_reason": "stop",
        }
        mock_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_resp

        provider = OllamaProvider("http://localhost:11434")
        text, tokens = provider.generate(
            model="gemma3:2b", system_prompt="Be helpful",
            transcript=[Turn(speaker=Speaker.USER, role="user", text="Hi", token_count=1)],
            objective="test", max_output_tokens=100, context_turns=5,
            provider_config=ProviderConfig(),
        )
        assert text == "Hello from Ollama"
        assert tokens == 5

    @patch("providers.ollama_provider.httpx.post")
    def test_generate_raises_on_no_model(self, mock_post: MagicMock) -> None:
        provider = OllamaProvider("http://localhost:11434")
        with pytest.raises(Exception, match="not configured"):
            provider.generate(
                model="", system_prompt="", transcript=[], objective="",
                max_output_tokens=100, context_turns=5, provider_config=ProviderConfig(),
            )


class TestOllamaStreaming:
    @patch("providers.ollama_provider.httpx.stream")
    def test_stream_yields_chunks(self, mock_stream_ctx: MagicMock) -> None:
        import threading
        lines = [
            json.dumps({"message": {"content": "Hello"}, "done": False}),
            json.dumps({"message": {"content": " world"}, "done": True, "eval_count": 3}),
        ]
        mock_resp = MagicMock()
        mock_resp.iter_lines.return_value = iter(lines)
        mock_resp.raise_for_status = MagicMock()
        mock_stream_ctx.return_value.__enter__ = MagicMock(return_value=mock_resp)
        mock_stream_ctx.return_value.__exit__ = MagicMock(return_value=False)

        provider = OllamaProvider("http://localhost:11434")
        chunks: list[str] = []
        done_result: list[tuple[str, int]] = []
        provider.generate_stream(
            model="gemma3:2b", system_prompt="", transcript=[], objective="",
            max_output_tokens=100, context_turns=5, provider_config=ProviderConfig(),
            on_token=chunks.append,
            on_done=lambda t, c: done_result.append((t, c)),
            stop_event=threading.Event(),
        )
        assert chunks == ["Hello", " world"]
        assert done_result == [("Hello world", 3)]


class TestPromptTranscoder:
    def test_gemma4_format(self) -> None:
        tc = Gemma4Transcoder()
        result = tc.transcode(
            messages=[Message(role="user", content="Hello"),
                      Message(role="assistant", content="Hi there")],
            system_prompt="Be helpful",
        )
        assert "<start_of_turn>user" in result
        assert "Be helpful" in result
        assert "<start_of_turn>model" in result
        assert "Hi there" in result

    def test_passthrough_format(self) -> None:
        tc = PassthroughTranscoder()
        result = tc.transcode(
            messages=[Message(role="user", content="test")], system_prompt="sys",
        )
        assert "[system] sys" in result
        assert "[user] test" in result

    def test_registry_gemma4(self) -> None:
        assert isinstance(get_transcoder("gemma4"), Gemma4Transcoder)

    def test_registry_fallback(self) -> None:
        assert isinstance(get_transcoder("nonexistent"), PassthroughTranscoder)


class TestNonRegression:
    def test_openai_caps(self) -> None:
        assert get_capabilities(ProviderName.OPENAI).supports_streaming is True

    def test_anthropic_caps(self) -> None:
        assert get_capabilities(ProviderName.ANTHROPIC).supports_streaming is True

    def test_gemini_caps(self) -> None:
        assert get_capabilities(ProviderName.GEMINI).supports_json_mode is True

    def test_speaker_openai(self) -> None:
        assert speaker_for_provider(ProviderName.OPENAI) == Speaker.OPENAI

    def test_speaker_anthropic(self) -> None:
        assert speaker_for_provider(ProviderName.ANTHROPIC) == Speaker.ANTHROPIC

    def test_speaker_gemini(self) -> None:
        assert speaker_for_provider(ProviderName.GEMINI) == Speaker.GEMINI
