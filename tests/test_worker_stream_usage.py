"""A final usage record can arrive while cancellation or stream teardown is in progress."""
import threading
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from core.types import ProgramSettings, ProviderName, SecretStr
from services.manual_turn import build_turn_adapter


def test_cancel_while_ollama_returns_usage():
    stop = threading.Event()
    cfg = ProgramSettings(ollama_model="fixture:latest", stream=True)

    def lines():
        yield '{"done":false,"message":{"content":"preview"}}'
        stop.set()
        yield '{"done":true,"message":{"content":"late"},"done_reason":"stop","eval_count":3,"prompt_eval_count":5}'

    chunks = []
    with patch("providers.ollama_provider.httpx.stream") as stream:
        stream.return_value.__enter__.return_value.iter_lines.side_effect = lines
        result = build_turn_adapter(ProviderName.OLLAMA, cfg, ()).execute_typed(
            history=(), objective="fixture", on_chunk=chunks.append, stop_event=stop,
        )
    assert result.cancelled and not result.complete and chunks == ["preview"]
    assert (result.input_tokens, result.output_tokens) == (5, 3)
    assert result.metrics["output_tokens_known"]


@pytest.mark.parametrize("provider", [ProviderName.OPENAI, ProviderName.GEMINI])
def test_usage_trailer_retains_previous_measurement(provider):
    key = SecretStr("fixture")
    cfg = ProgramSettings(openai_key=key, gemini_key=key, stream=True)
    with (patch("providers.openai_provider.OpenAI") as openai,
          patch("providers.gemini_provider.genai.Client") as google):
        choice = NS(finish_reason="stop", delta=NS(content="ok"))
        openai.return_value.chat.completions.create.return_value = [
            NS(choices=[choice], usage=NS(prompt_tokens=5, completion_tokens=None)),
            NS(choices=[], usage=NS(prompt_tokens=None, completion_tokens=3)),
        ]
        google.return_value.models.generate_content_stream.return_value = [
            NS(text="ok", candidates=[NS(finish_reason="STOP")],
               usage_metadata=NS(prompt_token_count=5, candidates_token_count=None)),
            NS(text="", candidates=[], usage_metadata=NS(prompt_token_count=None, candidates_token_count=3)),
        ]
        result = build_turn_adapter(provider, cfg, ()).execute_typed(history=(), objective="fixture")
    assert result.success and result.complete
    assert (result.input_tokens, result.output_tokens) == (5, 3)
