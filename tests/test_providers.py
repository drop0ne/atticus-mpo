"""tests/test_providers.py — provider adapter tests using mocks."""
from __future__ import annotations

import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from core.errors import ProviderAuthError
from core.types import ProviderConfig, ProviderName, Role, SecretStr, Speaker, Turn
from providers.base import _render_transcript, build_provider_prompt


class TestBuildProviderPrompt:
    def _turns(self) -> list[Turn]:
        return [
            Turn(speaker=Speaker.USER, role=Role.USER, text="hello"),
            Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="hi there"),
        ]

    def test_contains_provider_name(self) -> None:
        prompt = build_provider_prompt(
            provider_name="OpenAI", transcript=self._turns(), objective="do stuff", context_turns=10
        )
        assert "OpenAI" in prompt
        assert "do stuff" in prompt

    def test_context_turns_limits_history(self) -> None:
        turns = [Turn(speaker=Speaker.USER, role=Role.USER, text=f"msg{i}") for i in range(20)]
        prompt = build_provider_prompt(
            provider_name="Claude", transcript=turns, objective="obj", context_turns=3
        )
        assert "msg19" in prompt
        assert "msg18" in prompt
        assert "msg17" in prompt
        assert "msg16" not in prompt
        assert "msg0" not in prompt

    def test_empty_transcript(self) -> None:
        prompt = build_provider_prompt(
            provider_name="Claude", transcript=[], objective="obj", context_turns=10
        )
        assert "empty transcript" in prompt


class TestRenderTranscript:
    def test_empty(self) -> None:
        assert _render_transcript([]) == "<empty transcript>"

    def test_plugin_turn_shows_plugin_name(self) -> None:
        turn = Turn(speaker=Speaker.PLUGIN, role=Role.TOOL_RESULT, text="output", plugin_name="echo")
        rendered = _render_transcript([turn])
        assert "[plugin:echo]" in rendered


class TestOpenAIProvider:
    def test_generate_returns_text_and_tokens(self) -> None:
        with patch("providers.openai_provider.OpenAI") as mock_client_cls:
            mock_resp = MagicMock()
            mock_resp.choices[0].message.content = "response text"
            mock_resp.usage.completion_tokens = 10
            mock_client_cls.return_value.chat.completions.create.return_value = mock_resp

            from providers.openai_provider import OpenAIProvider

            provider = OpenAIProvider.__new__(OpenAIProvider)
            provider._client = mock_client_cls()

            turns = [Turn(speaker=Speaker.USER, role=Role.USER, text="q")]
            text, tokens = provider.generate(
                model="gpt-4o",
                system_prompt="sys",
                transcript=turns,
                objective="obj",
                max_output_tokens=100,
                context_turns=5,
                provider_config=ProviderConfig(),
            )
            assert text == "response text"
            assert tokens == 10
            request = mock_client_cls.return_value.chat.completions.create.call_args.kwargs
            assert request["max_completion_tokens"] == 100
            assert request["messages"][0]["role"] == "system"
            assert request["temperature"] == 0.7
            assert request["top_p"] == 1.0

    def test_generate_uses_developer_role_and_omits_sampling_for_gpt5(self) -> None:
        with patch("providers.openai_provider.OpenAI") as mock_client_cls:
            mock_resp = MagicMock()
            mock_resp.choices[0].message.content = "response text"
            mock_resp.usage.completion_tokens = 10
            mock_client_cls.return_value.chat.completions.create.return_value = mock_resp

            from providers.openai_provider import OpenAIProvider

            provider = OpenAIProvider.__new__(OpenAIProvider)
            provider._client = mock_client_cls()

            turns = [Turn(speaker=Speaker.USER, role=Role.USER, text="q")]
            provider.generate(
                model="gpt-5.2",
                system_prompt="sys",
                transcript=turns,
                objective="obj",
                max_output_tokens=100,
                context_turns=5,
                provider_config=ProviderConfig(),
            )

            request = mock_client_cls.return_value.chat.completions.create.call_args.kwargs
            assert request["max_completion_tokens"] == 100
            assert request["messages"][0]["role"] == "developer"
            assert "temperature" not in request
            assert "top_p" not in request
            assert "presence_penalty" not in request
            assert "frequency_penalty" not in request

    def test_generate_auth_error_raises_typed(self) -> None:
        class AuthenticationError(Exception):
            pass

        with patch("providers.openai_provider.OpenAI") as mock_client_cls:
            mock_client_cls.return_value.chat.completions.create.side_effect = AuthenticationError("bad key")

            from providers.openai_provider import OpenAIProvider

            provider = OpenAIProvider.__new__(OpenAIProvider)
            provider._client = mock_client_cls()

            with pytest.raises(ProviderAuthError):
                provider.generate(
                    model="gpt-4o",
                    system_prompt="",
                    transcript=[],
                    objective="",
                    max_output_tokens=100,
                    context_turns=5,
                    provider_config=ProviderConfig(),
                )

    def test_generate_auth_error_message_no_key(self) -> None:
        class AuthenticationError(Exception):
            pass

        with patch("providers.openai_provider.OpenAI") as mock_client_cls:
            mock_client_cls.return_value.chat.completions.create.side_effect = AuthenticationError(
                "sk-supersecretkey invalid"
            )

            from providers.openai_provider import OpenAIProvider

            provider = OpenAIProvider.__new__(OpenAIProvider)
            provider._client = mock_client_cls()

            with pytest.raises(ProviderAuthError) as exc_info:
                provider.generate(
                    model="gpt-4o",
                    system_prompt="",
                    transcript=[],
                    objective="",
                    max_output_tokens=100,
                    context_turns=5,
                    provider_config=ProviderConfig(),
                )
            assert "supersecretkey" not in exc_info.value.message


class TestAnthropicProvider:
    def test_generate_returns_text(self) -> None:
        with patch("providers.anthropic_provider.anthropic") as mock_ant:
            mock_block = MagicMock()
            mock_block.type = "text"
            mock_block.text = "hello from claude"
            mock_msg = MagicMock()
            mock_msg.content = [mock_block]
            mock_msg.usage.output_tokens = 7
            mock_ant.Anthropic.return_value.messages.create.return_value = mock_msg

            from providers.anthropic_provider import AnthropicProvider

            provider = AnthropicProvider.__new__(AnthropicProvider)
            provider._client = mock_ant.Anthropic()

            text, tokens = provider.generate(
                model="claude-sonnet-4-20250514",
                system_prompt="",
                transcript=[],
                objective="",
                max_output_tokens=100,
                context_turns=5,
                provider_config=ProviderConfig(),
            )
            assert text == "hello from claude"
            assert tokens == 7
            kwargs = mock_ant.Anthropic.return_value.messages.create.call_args.kwargs
            assert kwargs["temperature"] == 0.7
            assert "top_p" not in kwargs

    def test_generate_can_send_top_p_only(self) -> None:
        with patch("providers.anthropic_provider.anthropic") as mock_ant:
            mock_block = MagicMock()
            mock_block.type = "text"
            mock_block.text = "hello from claude"
            mock_msg = MagicMock()
            mock_msg.content = [mock_block]
            mock_msg.usage.output_tokens = 7
            mock_ant.Anthropic.return_value.messages.create.return_value = mock_msg

            from providers.anthropic_provider import AnthropicProvider

            provider = AnthropicProvider.__new__(AnthropicProvider)
            provider._client = mock_ant.Anthropic()

            provider.generate(
                model="claude-sonnet-4-6",
                system_prompt="",
                transcript=[],
                objective="",
                max_output_tokens=100,
                context_turns=5,
                provider_config=ProviderConfig(
                    temperature_enabled=False,
                    top_p=0.88,
                    top_p_enabled=True,
                ),
            )
            kwargs = mock_ant.Anthropic.return_value.messages.create.call_args.kwargs
            assert kwargs["top_p"] == 0.88
            assert "temperature" not in kwargs


class TestGeminiProvider:
    def test_generate_returns_text(self) -> None:
        with patch("providers.gemini_provider.genai") as mock_genai, patch("providers.gemini_provider.genai_types") as _mock_types:
            mock_response = MagicMock()
            mock_response.text = "hello from gemini"
            mock_response.usage_metadata.candidates_token_count = 9
            mock_genai.Client.return_value.models.generate_content.return_value = mock_response

            from providers.gemini_provider import GeminiProvider

            provider = GeminiProvider.__new__(GeminiProvider)
            provider._client = mock_genai.Client()

            text, tokens = provider.generate(
                model="gemini-2.5-flash",
                system_prompt="",
                transcript=[],
                objective="",
                max_output_tokens=100,
                context_turns=5,
                provider_config=ProviderConfig(),
            )
            assert text == "hello from gemini"
            assert tokens == 9




    def test_generate_uses_system_instruction_and_clean_contents(self) -> None:
        with patch("providers.gemini_provider.genai") as mock_genai, patch("providers.gemini_provider.genai_types") as mock_types:
            mock_response = MagicMock()
            mock_response.text = "hello from gemini"
            mock_response.usage_metadata.candidates_token_count = 9
            mock_genai.Client.return_value.models.generate_content.return_value = mock_response
            mock_types.GenerateContentConfig.side_effect = lambda **kwargs: kwargs

            from providers.gemini_provider import GeminiProvider

            provider = GeminiProvider.__new__(GeminiProvider)
            provider._client = mock_genai.Client()

            turns = [
                Turn(speaker=Speaker.USER, role=Role.USER, text="User question"),
                Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="OpenAI answer"),
            ]
            provider.generate(
                model="gemini-2.5-flash",
                system_prompt="system rules",
                transcript=turns,
                objective="Solve the task",
                max_output_tokens=100,
                context_turns=5,
                provider_config=ProviderConfig(),
            )

            kwargs = mock_genai.Client.return_value.models.generate_content.call_args.kwargs
            assert kwargs["config"]["system_instruction"] == "system rules"
            assert kwargs["contents"] == [
                {"role": "user", "parts": [{"text": "User question"}]},
                {"role": "model", "parts": [{"text": "OpenAI answer"}]},
                {
                    "role": "user",
                    "parts": [
                        {
                            "text": "Shared objective:\nSolve the task\n\nContinue the conversation honestly and concretely. Build on prior turns without repeating them verbatim."
                        }
                    ],
                },
            ]

    def test_generate_uses_default_model_when_blank(self) -> None:
        with patch("providers.gemini_provider.genai") as mock_genai, patch("providers.gemini_provider.genai_types") as mock_types:
            mock_response = MagicMock()
            mock_response.text = "hello from gemini"
            mock_response.usage_metadata.candidates_token_count = 9
            mock_genai.Client.return_value.models.generate_content.return_value = mock_response
            mock_types.GenerateContentConfig.side_effect = lambda **kwargs: kwargs

            from providers.gemini_provider import GeminiProvider

            provider = GeminiProvider.__new__(GeminiProvider)
            provider._client = mock_genai.Client()

            provider.generate(
                model="",
                system_prompt="",
                transcript=[],
                objective="",
                max_output_tokens=100,
                context_turns=5,
                provider_config=ProviderConfig(),
            )

            kwargs = mock_genai.Client.return_value.models.generate_content.call_args.kwargs
            assert kwargs["model"] == "gemini-2.5-flash"

class TestStreamCancellation:
    def test_openai_stream_stops_on_event(self) -> None:
        stop = threading.Event()

        def fake_stream() -> object:
            for i in range(10):
                if i == 3:
                    stop.set()
                chunk = MagicMock()
                chunk.choices = [MagicMock()]
                chunk.choices[0].delta.content = f"chunk{i}"
                chunk.usage = None
                yield chunk

        with patch("providers.openai_provider.OpenAI") as mock_client_cls:
            mock_client_cls.return_value.chat.completions.create.return_value = fake_stream()

            from providers.openai_provider import OpenAIProvider

            provider = OpenAIProvider.__new__(OpenAIProvider)
            provider._client = mock_client_cls()

            received: list[str] = []
            final: list[str] = []

            provider.generate_stream(
                model="gpt-4o",
                system_prompt="",
                transcript=[],
                objective="",
                max_output_tokens=100,
                context_turns=5,
                provider_config=ProviderConfig(),
                on_token=lambda chunk: received.append(chunk),
                on_done=lambda text, _tokens: final.append(text),
                stop_event=stop,
            )
            assert len(received) <= 4
            assert len(final) == 1

    def test_anthropic_stream_stops_on_event(self) -> None:
        stop = threading.Event()
        on_done_calls = 0
        received: list[str] = []
        final_payload: list[tuple[str, int]] = []

        class FakeStream:
            def __init__(self) -> None:
                self._chunks = ["a", "b", "c", "d", "e"]

            def __enter__(self) -> FakeStream:
                return self

            def __exit__(self, *_args: object) -> None:
                return None

            @property
            def text_stream(self) -> object:
                def iterator() -> object:
                    for idx, chunk in enumerate(self._chunks):
                        if idx == 2:
                            stop.set()
                        yield chunk
                return iterator()

            def get_final_message(self) -> object:
                return SimpleNamespace(usage=SimpleNamespace(output_tokens=5))

        with patch("providers.anthropic_provider.anthropic") as mock_ant:
            mock_ant.Anthropic.return_value.messages.stream.return_value = FakeStream()

            from providers.anthropic_provider import AnthropicProvider

            provider = AnthropicProvider.__new__(AnthropicProvider)
            provider._client = mock_ant.Anthropic()

            def on_done(text: str, tokens: int) -> None:
                nonlocal on_done_calls
                on_done_calls += 1
                final_payload.append((text, tokens))

            provider.generate_stream(
                model="claude-sonnet-4-20250514",
                system_prompt="",
                transcript=[],
                objective="",
                max_output_tokens=100,
                context_turns=5,
                provider_config=ProviderConfig(),
                on_token=lambda chunk: received.append(chunk),
                on_done=on_done,
                stop_event=stop,
            )

            assert received == ["a", "b"]
            assert on_done_calls == 1
            assert final_payload == [("ab", 5)]


class TestAnthropicParameterGuard:
    """Tests for the Anthropic top_p guard — applies to ALL Claude models."""

    def test_guard_active_for_opus(self) -> None:
        from providers.anthropic_provider import _needs_top_p_guard
        assert _needs_top_p_guard("claude-opus-4-20250514") is True
        assert _needs_top_p_guard("claude-opus-4-6") is True

    def test_guard_active_for_sonnet(self) -> None:
        from providers.anthropic_provider import _needs_top_p_guard
        assert _needs_top_p_guard("claude-sonnet-4-20250514") is True
        assert _needs_top_p_guard("claude-sonnet-4-6") is True

    def test_guard_active_for_haiku(self) -> None:
        from providers.anthropic_provider import _needs_top_p_guard
        assert _needs_top_p_guard("claude-haiku-4-5-20251001") is True

    def test_guard_active_for_unknown_model(self) -> None:
        from providers.anthropic_provider import _needs_top_p_guard
        assert _needs_top_p_guard("claude-future-model") is True

    def test_guard_active_for_empty_string(self) -> None:
        from providers.anthropic_provider import _needs_top_p_guard
        assert _needs_top_p_guard("") is True


class TestProviderRegistry:
    def test_factory_routes_gpt52_to_reasoning_provider(self) -> None:
        from providers.model_catalog import ModelCatalogService
        from providers.registry import create_provider

        option = ModelCatalogService().get_model_option(ProviderName.OPENAI, "gpt-5.2")
        with patch("providers.registry.OpenAIO1Provider") as mock_cls:
            mock_instance = mock_cls.return_value
            provider = create_provider(SecretStr("test-key"), option)
            assert provider is mock_instance
            mock_cls.assert_called_once_with("test-key")

    def test_factory_routes_modern_anthropic_to_guarded_provider(self) -> None:
        from providers.model_catalog import ModelCatalogService
        from providers.registry import create_provider

        option = ModelCatalogService().get_model_option(ProviderName.ANTHROPIC, "claude-sonnet-4-6")
        with patch("providers.registry.AnthropicGuardedProvider") as mock_cls:
            mock_instance = mock_cls.return_value
            provider = create_provider(SecretStr("test-key"), option)
            assert provider is mock_instance
            mock_cls.assert_called_once_with("test-key")
