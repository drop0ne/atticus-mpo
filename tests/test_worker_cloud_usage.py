"""Malformed cloud content must not erase measurements already supplied by the SDK."""
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from core.types import ProgramSettings, ProviderName, SecretStr
from services.manual_turn import build_turn_adapter


@pytest.mark.parametrize("stream", [False, True], ids=["sync", "stream"])
@pytest.mark.parametrize("provider", [ProviderName.OPENAI, ProviderName.GEMINI, ProviderName.ANTHROPIC])
def test_cloud_usage_before_malformed_content(provider, stream):
    key = SecretStr("fixture")
    cfg = ProgramSettings(openai_key=key, gemini_key=key, anthropic_key=key, stream=stream)
    with (patch("providers.openai_provider.OpenAI") as openai,
          patch("providers.gemini_provider.genai.Client") as google,
          patch("providers.anthropic_provider.anthropic.Anthropic") as anthropic):
        # Each synthetic provider supplies a malformed text field alongside valid counts.
        bad = {"unexpected": "object"}
        choice = NS(finish_reason="stop", delta=NS(content=bad), message=NS(content=bad))
        reply = NS(choices=[choice], usage=NS(prompt_tokens=5, completion_tokens=3))
        openai.return_value.chat.completions.create.return_value = [reply] if stream else reply
        gemini = NS(text=bad, candidates=[NS(finish_reason="STOP")],
                    usage_metadata=NS(prompt_token_count=5, candidates_token_count=3))
        google.return_value.models.generate_content_stream.return_value = [gemini]
        google.return_value.models.generate_content.return_value = gemini
        message = NS(content=[NS(type="text", text=bad)], stop_reason="end_turn",
                     usage=NS(input_tokens=5, output_tokens=3))
        anthropic.return_value.messages.create.return_value = message
        context = anthropic.return_value.messages.stream.return_value.__enter__.return_value
        context.text_stream = [bad]
        context.get_final_message.return_value = message

        result = build_turn_adapter(provider, cfg, ()).execute_typed(history=(), objective="fixture")
    assert not result.success and not result.complete
    assert result.metrics["output_tokens_known"] is True
    assert (result.input_tokens, result.output_tokens) == (5, 3)


@pytest.mark.parametrize("bad", [{}, [], False, 0])
@pytest.mark.parametrize("provider", [ProviderName.OPENAI, ProviderName.GEMINI])
def test_malformed_falsey_stop_cannot_finalize_preview(provider, bad):
    key = SecretStr("fixture")
    cfg = ProgramSettings(openai_key=key, gemini_key=key, stream=True)
    with (patch("providers.openai_provider.OpenAI") as openai,
          patch("providers.gemini_provider.genai.Client") as google):
        openai.return_value.chat.completions.create.return_value = [
            NS(choices=[NS(delta=NS(content="preview"), finish_reason=None)], usage=None),
            NS(choices=[NS(delta=NS(content=bad), finish_reason="stop")],
               usage=NS(prompt_tokens=5, completion_tokens=3)),
        ]
        google.return_value.models.generate_content_stream.return_value = [
            NS(text="preview", candidates=[]),
            NS(text=bad, candidates=[NS(finish_reason="STOP")],
               usage_metadata=NS(prompt_token_count=5, candidates_token_count=3)),
        ]
        result = build_turn_adapter(provider, cfg, ()).execute_typed(history=(), objective="fixture")
    assert not result.success and not result.complete
    assert (result.input_tokens, result.output_tokens) == (5, 3)
