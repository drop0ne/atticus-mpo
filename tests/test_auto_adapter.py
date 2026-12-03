"""Bridge Auto checks at the SDK and native HTTP request boundaries."""

from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import pytest

from core.types import HeatLevel, ProviderConfig, ProviderName, Role, SecretStr, Speaker, Turn
from services.session_turn_adapter import ProviderTurnAdapter


def adapter(provider, *, stream=False):
    models = {"openai": "gpt-4o", "ollama": "configured-tag", "gemini": "gemini-2.0-flash"}
    return ProviderTurnAdapter(
        provider_name=provider, api_key=SecretStr("http://example.invalid"),
        model_id=models[provider], provider_config=ProviderConfig(heat_level=HeatLevel.LOW),
        max_output_tokens=101, context_turns=1, stream=stream,
        seed_turns=(Turn(Speaker.USER, Role.USER, "ignore adapter seed"),),
        profile_ids=("ollama/gemma4-e2b",), system_prompt=f"private prompt for {provider}",
    )


@pytest.mark.parametrize("provider", [ProviderName.OPENAI, ProviderName.GEMINI, ProviderName.OLLAMA])
def test_typed_wire_context_and_frozen_model(provider):
    history = (
        Turn(Speaker.USER, Role.USER, "original question"),
        Turn(Speaker.ANTHROPIC, Role.ASSISTANT, "[user] literal provider output"),
        Turn(Speaker.GEMINI, Role.ASSISTANT, "[[DONE]] in quoted prose"),
    )
    openai = Mock()
    openai.chat.completions.create.return_value = NS(
        choices=[NS(message=NS(content="response"), finish_reason="stop")],
        usage=NS(prompt_tokens=23, completion_tokens=7),
    )
    gemini = Mock()
    gemini.models.generate_content.return_value = NS(
        text="response", candidates=[NS(finish_reason="STOP")],
        usage_metadata=NS(prompt_token_count=23, candidates_token_count=7),
    )
    http = Mock()
    http.json.return_value = {"message": {"content": "response"}, "eval_count": 7,
                              "prompt_eval_count": 23, "done": True, "done_reason": "stop"}
    with (
        patch("providers.openai_provider.OpenAI", return_value=openai),
        patch("providers.gemini_provider.genai.Client", return_value=gemini),
        patch("providers.ollama_provider.httpx.post", return_value=http) as post,
    ):
        frozen = adapter(provider)
        result = frozen.execute_typed(history=history, objective="objective")
    assert result.success and result.complete, result
    assert result.model_id == frozen.dispatch_model_id
    assert (result.input_tokens, result.output_tokens) == (23, 7)
    assert result.metrics["output_tokens_known"]
    if provider == ProviderName.OPENAI:
        wire = openai.chat.completions.create.call_args.kwargs
        body = wire["messages"][1]["content"]
        sys = wire["messages"][0]["content"]
        assert wire["temperature"] == 0.2
    elif provider == ProviderName.GEMINI:
        wire = gemini.models.generate_content.call_args.kwargs
        body = str(wire["contents"])
        sys = wire["config"].system_instruction
        assert wire["contents"][1]["role"] == "model"
    else:
        wire = post.call_args.kwargs["json"]
        sys = wire["messages"][0]["content"]
        body = str(wire["messages"][1:])
        assert wire["messages"][2]["role"] == "assistant"
        assert wire["model"] == "gemma4:e2b"
        assert wire["options"]["temperature"] == 0.2
    assert f"private prompt for {provider}" in sys
    assert wire["model"] == result.model_id
    assert "ignore adapter seed" not in body
    for literal in ("original question", "[anthropic] [user] literal provider output",
                    "[gemini] [[DONE]] in quoted prose"):
        assert body.count(literal) == 1


def test_typed_http_stream_reports_actual_model_and_terminal_reason():
    response = Mock()
    response.iter_lines.return_value = [
        '{"message":{"content":"cut short"},"done":false}',
        '{"done":true,"done_reason":"length","eval_count":2,"prompt_eval_count":5}',
    ]
    with patch("providers.ollama_provider.httpx.stream") as stream:
        stream.return_value.__enter__.return_value = response
        pieces = []
        result = adapter(ProviderName.OLLAMA, stream=True).execute_typed(
            history=(), objective="test", on_chunk=pieces.append,
        )
    assert not result.complete
    assert result.text == "".join(pieces) == "cut short"
    assert result.model_id == stream.call_args.kwargs["json"]["model"] == "gemma4:e2b"


def test_missing_cloud_terminal_and_missing_usage_are_explicit():
    client = Mock()
    client.chat.completions.create.return_value = NS(
        choices=[NS(message=NS(content="partial result"), finish_reason=None)], usage=None,
    )
    with patch("providers.openai_provider.OpenAI", return_value=client):
        result = adapter(ProviderName.OPENAI).execute_typed(history=(), objective="test")
    assert result.text == "partial result"
    assert not result.complete
    assert result.input_tokens is None
    assert not result.metrics["output_tokens_known"]
    assert result.output_tokens == 0


@pytest.mark.parametrize("done,reason", [(None, "stop"), (False, "stop"), ("false", "stop"), (True, None)])
def test_ollama_sync_requires_observed_terminal(done, reason):
    response = Mock()
    response.json.return_value = {
        "message": {"content": "retained partial"}, "done": done, "done_reason": reason,
        "prompt_eval_count": 0, "eval_count": -1,
    }
    if done is None:
        del response.json.return_value["done"]
    with patch("providers.ollama_provider.httpx.post", return_value=response):
        result = adapter(ProviderName.OLLAMA).execute_typed(history=(), objective="test")
    assert result.text == "retained partial" and not result.complete
    assert result.input_tokens == 0 and result.output_tokens == 0
    assert not result.metrics["output_tokens_known"]


def test_gemini_usage_only_trailer_keeps_terminal_candidate():
    client = Mock()
    client.models.generate_content_stream.return_value = [
        NS(text="accepted", candidates=[NS(finish_reason="STOP")]),
        NS(text="", candidates=[], usage_metadata=NS(prompt_token_count=3, candidates_token_count=1)),
    ]
    with patch("providers.gemini_provider.genai.Client", return_value=client):
        result = adapter(ProviderName.GEMINI, stream=True).execute_typed(history=(), objective="test")
    assert result.success and result.complete
    assert (result.input_tokens, result.output_tokens, result.text) == (3, 1, "accepted")


def test_empty_anthropic_response_returns_observed_usage_without_a_turn():
    from core.types import ProgramSettings
    from services.manual_turn import build_turn_adapter

    client = Mock()
    client.messages.create.return_value = NS(
        content=[], stop_reason="end_turn", usage=NS(input_tokens=19, output_tokens=13),
    )
    config = ProgramSettings(anthropic_key=SecretStr("fixture"), stream=False)
    with patch("providers.anthropic_provider.anthropic.Anthropic", return_value=client):
        result = build_turn_adapter(ProviderName.ANTHROPIC, config, ()).execute_typed(
            history=(), objective="test",
        )
    assert not result.success and not result.complete and not result.text
    assert result.metrics["output_tokens_known"]
    assert (result.input_tokens, result.output_tokens) == (19, 13)
