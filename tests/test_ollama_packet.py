"""tests/test_ollama_packet.py — OllamaProvider packet API tests."""
from __future__ import annotations

import json
import threading
from unittest.mock import MagicMock, patch

import pytest

from core.errors import ProviderError
from core.provider_contract import ProviderResult, TaskPacket
from core.types import ProviderConfig, ProviderName, SecretStr
from providers.ollama_provider import OllamaProvider
from services.session_turn_adapter import ProviderTurnAdapter


class TestOllamaExecutePacket:

    def _make_packet(self, **overrides: object) -> TaskPacket:
        defaults: dict[str, object] = {
            "system_prompt": "Be helpful.",
            "model_id": "gemma3:2b",
            "transcript": (),
            "objective": "Test.",
            "max_output_tokens": 100,
            "context_turns": 5,
            "provider_config": ProviderConfig(),
        }
        defaults.update(overrides)
        return TaskPacket(**defaults)  # type: ignore[arg-type]

    @patch("providers.ollama_provider.httpx.post")
    def test_returns_provider_result(self, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "message": {"content": "Hello from packet"},
            "eval_count": 7,
            "prompt_eval_count": 12,
            "done_reason": "stop",
        }
        mock_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_resp

        provider = OllamaProvider("http://localhost:11434")
        result = provider.execute_packet(self._make_packet())

        assert isinstance(result, ProviderResult)
        assert result.text == "Hello from packet"
        assert result.output_tokens == 7
        assert result.input_tokens == 12
        assert result.finish_reason == "stop"

    @patch("providers.ollama_provider.httpx.post")
    def test_rejects_invalid_json_and_wrong_top_level_type(self, mock_post: MagicMock) -> None:
        provider = OllamaProvider("http://localhost:11434")
        mock_post.return_value.json.side_effect = ValueError("invalid JSON")
        with pytest.raises(ProviderError, match="invalid JSON"):
            provider.execute_packet(self._make_packet())

        mock_post.return_value.json.side_effect = None
        mock_post.return_value.json.return_value = ["unexpected array"]
        with pytest.raises(ProviderError, match="JSON object"):
            provider.execute_packet(self._make_packet())

    def test_raises_on_empty_model(self) -> None:
        provider = OllamaProvider("http://localhost:11434")
        with pytest.raises(Exception, match="not configured"):
            provider.execute_packet(self._make_packet(model_id=""))

    @patch("providers.ollama_provider.httpx.post")
    def test_passes_options(self, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "message": {"content": "ok"},
            "eval_count": 1,
        }
        mock_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_resp

        pcfg = ProviderConfig(temperature=0.3, temperature_enabled=True)
        provider = OllamaProvider("http://localhost:11434")
        provider.execute_packet(self._make_packet(
            provider_config=pcfg,
            max_output_tokens=256,
        ))

        payload = mock_post.call_args.kwargs["json"]
        assert payload["options"]["temperature"] == 0.3
        assert payload["options"]["num_predict"] == 256
        assert payload["stream"] is False


class TestOllamaExecutePacketStream:

    def _make_packet(self, **overrides: object) -> TaskPacket:
        defaults: dict[str, object] = {
            "system_prompt": "sys",
            "model_id": "gemma3:2b",
            "transcript": (),
            "objective": "obj",
            "max_output_tokens": 100,
            "context_turns": 5,
            "provider_config": ProviderConfig(),
            "stream": True,
        }
        defaults.update(overrides)
        return TaskPacket(**defaults)  # type: ignore[arg-type]

    @patch("providers.ollama_provider.httpx.stream")
    def test_streams_and_calls_done(self, mock_stream_ctx: MagicMock) -> None:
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
        provider.execute_packet_stream(
            self._make_packet(),
            on_token=chunks.append,
            on_done=lambda t, c: done_result.append((t, c)),
            stop_event=threading.Event(),
        )
        assert chunks == ["Hello", " world"]
        assert done_result == [("Hello world", 3)]

    @patch("providers.ollama_provider.httpx.stream")
    def test_cancellation(self, mock_stream_ctx: MagicMock) -> None:
        stop = threading.Event()
        lines = [
            json.dumps({"message": {"content": "A"}, "done": False}),
            json.dumps({"message": {"content": "B"}, "done": False}),
            json.dumps({"message": {"content": "C"}, "done": True, "eval_count": 3}),
        ]

        def iter_with_stop():
            for i, line in enumerate(lines):
                if i == 1:
                    stop.set()
                yield line

        mock_resp = MagicMock()
        mock_resp.iter_lines.return_value = iter_with_stop()
        mock_resp.raise_for_status = MagicMock()
        mock_stream_ctx.return_value.__enter__ = MagicMock(return_value=mock_resp)
        mock_stream_ctx.return_value.__exit__ = MagicMock(return_value=False)

        provider = OllamaProvider("http://localhost:11434")
        chunks: list[str] = []
        done_result: list[tuple[str, int]] = []
        provider.execute_packet_stream(
            self._make_packet(),
            on_token=chunks.append,
            on_done=lambda t, c: done_result.append((t, c)),
            stop_event=stop,
        )
        assert len(chunks) <= 2

    def test_raises_on_empty_model(self) -> None:
        provider = OllamaProvider("http://localhost:11434")
        with pytest.raises(Exception, match="not configured"):
            provider.execute_packet_stream(
                self._make_packet(model_id=""),
                on_token=lambda t: None,
                on_done=lambda t, c: None,
                stop_event=threading.Event(),
            )


@pytest.mark.parametrize("terminal", [True, False], ids=["length-limit", "premature-eof"])
def test_stream_dispatch_delivers_metadata_or_reports_missing_terminal(terminal: bool) -> None:
    lines = [json.dumps({"message": {"content": "partial"}, "done": False})]
    if terminal:
        lines.append(json.dumps({
            "message": {"content": ""}, "done": True, "done_reason": "length",
            "prompt_eval_count": 12, "eval_count": 3,
        }))
    adapter = ProviderTurnAdapter(
        provider_name=ProviderName.OLLAMA, api_key=SecretStr("http://localhost:11434"),
        model_id="local-fixture", provider_config=ProviderConfig(), max_output_tokens=16,
        context_turns=3, stream=True,
    )
    chunks: list[str] = []
    with patch("providers.ollama_provider.httpx.stream") as stream:
        stream.return_value.__enter__.return_value.iter_lines.return_value = lines
        result = adapter(
            system_prompt="system", transcript_context=(), objective="obj", on_chunk=chunks.append,
        )
    assert chunks == ["partial"]
    if terminal:
        assert result.success and result.text == "partial"
        assert result.input_tokens == 12 and result.output_tokens == 3
        assert result.finish_reason == "length" and not result.complete
    else:
        assert not result.success and not result.cancelled
        assert "terminal" in result.error
