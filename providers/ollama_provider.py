"""
providers/ollama_provider.py

Native Ollama adapter using the Ollama REST API.

Sprint B2 — first local-runtime provider landing.

Uses POST /api/chat for chat completions with NDJSON streaming.
Does NOT use the OpenAI-compatible shim.
"""
from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator

import httpx

from core.errors import ProviderError
from core.logging_config import get_logger
from core.measurements import measured_tokens
from core.provider_contract import ProviderResult, TaskPacket
from core.trace_context import trace_fields
from core.types import ProviderConfig, Turn
from providers.base import BaseProvider

log = get_logger("ollama_provider")

# B4 Hotfix (P1): Dual timeout configuration for Ollama.
# Connection/model-load can take 3-5 minutes for 20-27B models (cold load).
# Mid-stream chunk stall should fail faster.
_DEFAULT_TIMEOUT = 360.0   # seconds — default for connection/model-load + sync
_STREAM_READ_TIMEOUT = 120.0  # seconds — max wait between stream chunks (hardcoded)


def _ndjson_records(response: httpx.Response, stop_event: threading.Event) -> Iterator[bytes]:
    """Frame decompressed bytes on LF only. UTF-8 characters can span chunks."""
    if not isinstance(response, httpx.Response) and not hasattr(type(response), "iter_bytes"):
        # Legacy text-only transports supply one already-framed record per item.
        # A real HTTPX response always uses bytes, even on decoding failure.
        for line in response.iter_lines():
            yield line.encode("utf-8")
        return

    pending = bytearray()
    for block in response.iter_bytes():
        start = 0
        while (end := block.find(b"\n", start)) >= 0:
            pending.extend(block[start:end])
            yield bytes(pending).removesuffix(b"\r")
            pending.clear()
            start = end + 1
        if stop_event.is_set():
            return
        pending.extend(block[start:])
    if pending:
        yield bytes(pending)


def _stream_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate stream key")
    return obj


def _invalid_constant(value: str) -> None:
    raise ValueError("Non-JSON stream constant")


class OllamaProvider(BaseProvider):
    """Native Ollama provider adapter.

    The ``api_key`` parameter receives the Ollama endpoint URL
    (e.g. ``http://localhost:11434``) via ``ProgramSettings.key_for(OLLAMA)``.

    ``timeout_seconds`` controls both the sync request timeout and the
    streaming connect/model-load timeout.  Stream-read timeout remains
    hardcoded at ``_STREAM_READ_TIMEOUT`` (120 s).
    """

    def __init__(self, api_key: str, *, timeout_seconds: float = _DEFAULT_TIMEOUT) -> None:
        super().__init__(api_key)
        # api_key carries the endpoint URL for Ollama
        self._endpoint = api_key.rstrip("/") if api_key else "http://localhost:11434"
        self._timeout_seconds = timeout_seconds

    # ── helpers ──────────────────────────────────────────────────

    def _build_messages(
        self,
        system_prompt: str,
        transcript: list[Turn],
        context_turns: int,
    ) -> list[dict[str, str]]:
        """Build Ollama chat messages from transcript."""
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        tail = transcript[-context_turns:] if context_turns else transcript
        for turn in tail:
            role = "assistant" if turn.role == "assistant" else "user"
            messages.append({"role": role, "content": turn.text})
        return messages

    def _build_options(self, provider_config: ProviderConfig) -> dict[str, object]:
        """Map ProviderConfig to Ollama options dict."""
        opts: dict[str, object] = {}
        if provider_config.temperature_enabled:
            opts["temperature"] = provider_config.temperature
        if provider_config.top_p_enabled:
            opts["top_p"] = provider_config.top_p
        return opts

    def _build_payload(
        self,
        *,
        model: str,
        system_prompt: str,
        transcript: list[Turn],
        context_turns: int,
        provider_config: ProviderConfig,
        max_output_tokens: int,
        stream: bool,
    ) -> dict[str, object]:
        """Build the /api/chat payload dict.

        Shared between legacy generate()/generate_stream() and
        packet-based execute_packet()/execute_packet_stream().
        """
        messages = self._build_messages(system_prompt, transcript, context_turns)
        options = self._build_options(provider_config)
        if max_output_tokens:
            options["num_predict"] = max_output_tokens
        return {
            "model": model,
            "messages": messages,
            "stream": stream,
            "options": options,
        }

    # ── generate (sync) ──────────────────────────────────────────

    def generate(
        self,
        *,
        model: str,
        system_prompt: str,
        transcript: list[Turn],
        objective: str,
        max_output_tokens: int,
        context_turns: int,
        provider_config: ProviderConfig,
    ) -> tuple[str, int]:
        """Synchronous generation via POST /api/chat (stream=false)."""
        log.debug("generate: model=%s context_turns=%d max_tokens=%d  %s", model, context_turns, max_output_tokens, trace_fields())
        if not model:
            raise ProviderError("Ollama model not configured")

        payload = self._build_payload(
            model=model,
            system_prompt=system_prompt,
            transcript=transcript,
            context_turns=context_turns,
            provider_config=provider_config,
            max_output_tokens=max_output_tokens,
            stream=False,
        )

        data = self._post_sync(model, payload)
        content = data.get("message", {}).get("content", "")
        # Ollama returns token counts when available
        self._last_output_tokens = data.get("eval_count")
        eval_count = data.get("eval_count", 0)
        prompt_count = data.get("prompt_eval_count", 0)
        self._last_input_tokens = prompt_count if prompt_count else None
        self._last_finish_reason = data.get("done_reason", "stop")

        token_count = eval_count if eval_count else 0
        if not token_count:
            log.warning("Ollama did not return token counts for model=%s  %s", model, trace_fields())

        return content, token_count

    # ── generate_stream ──────────────────────────────────────────

    def generate_stream(
        self,
        *,
        model: str,
        system_prompt: str,
        transcript: list[Turn],
        objective: str,
        max_output_tokens: int,
        context_turns: int,
        provider_config: ProviderConfig,
        on_token: Callable[[str], None],
        on_done: Callable[[str, int], None],
        stop_event: threading.Event,
        strict_terminal: bool = False,
    ) -> None:
        """Streaming generation via POST /api/chat with NDJSON lines."""
        log.debug("generate_stream: model=%s context_turns=%d  %s", model, context_turns, trace_fields())
        if not model:
            raise ProviderError("Ollama model not configured")

        payload = self._build_payload(
            model=model,
            system_prompt=system_prompt,
            transcript=transcript,
            context_turns=context_turns,
            provider_config=provider_config,
            max_output_tokens=max_output_tokens,
            stream=True,
        )

        url = f"{self._endpoint}/api/chat"
        full_text = ""
        token_count = 0

        # B4 Hotfix (P1): Dual timeout — generous connect for cold model load,
        # shorter read timeout for mid-stream stalls.
        timeout = httpx.Timeout(
            connect=self._timeout_seconds,
            read=_STREAM_READ_TIMEOUT,
            write=30.0,
            pool=30.0,
        )
        stream_started = False
        stream_error = ""
        self._last_input_tokens = None
        self._last_output_tokens = None
        self._last_finish_reason = None
        try:
            with httpx.stream(
                "POST", url, json=payload, timeout=timeout,
            ) as resp:
                resp.raise_for_status()
                for record in _ndjson_records(resp, stop_event):
                    if not record.strip(b" \t\r"):
                        if stop_event.is_set():
                            break
                        continue
                    try:
                        # Decode strictly per record. A bad frame poisons completion
                        # but must not lose a later, independently valid usage frame.
                        line = record.decode("utf-8")
                        chunk = json.loads(line, object_pairs_hook=_stream_object, parse_constant=_invalid_constant)
                    except (ValueError, RecursionError):
                        chunk = None
                    if not isinstance(chunk, dict):
                        stream_error = "Ollama returned a malformed stream record"
                        if stop_event.is_set():
                            break
                        continue

                    # Once any record fails, drain only for measurements. A valid
                    # stop cannot restore integrity or finalize the earlier preview.
                    done = chunk.get("done")
                    if done is True or strict_terminal:
                        if (outputs := measured_tokens(chunk.get("eval_count"))) is not None:
                            self._last_output_tokens = outputs
                        if (inputs := measured_tokens(chunk.get("prompt_eval_count"))) is not None:
                            self._last_input_tokens = inputs
                    if stop_event.is_set():
                        log.info("Ollama stream cancelled by stop_event")
                        break
                    msg = chunk.get("message", {"content": ""} if done is True else None)
                    text = msg.get("content") if isinstance(msg, dict) else None
                    if "error" in chunk:
                        stream_error = "Ollama reported a stream error"
                    elif type(done) is not bool or not isinstance(text, str):
                        stream_error = "Ollama returned an invalid stream record"
                    elif text:
                        try:
                            text.encode("utf-8")
                        except UnicodeEncodeError:
                            stream_error = "Ollama returned invalid stream text"
                    if stream_error:
                        if done is True:
                            break
                        continue
                    if text:
                        stream_started = True
                        full_text += text
                        on_token(text)
                    if done:
                        token_count = self._last_output_tokens or 0
                        self._last_finish_reason = chunk.get("done_reason", None if strict_terminal else "stop")
                        break
                else:
                    if not stop_event.is_set() and not stream_error:
                        raise ProviderError("Ollama stream ended before its terminal response")
                if stream_error:
                    # No raw provider error payloads or malformed NDJSON in logs.
                    raise ProviderError(stream_error)

        except httpx.ConnectError as exc:
            raise ProviderError(
                f"Cannot connect to Ollama at {self._endpoint}: {exc}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise ProviderError(
                f"Ollama returned HTTP {exc.response.status_code}"
            ) from exc
        except httpx.TimeoutException as exc:
            # B4 Hotfix (P1): Detailed timeout with phase info
            phase = "mid-stream" if stream_started else "connection/model-load"
            timeout_val = _STREAM_READ_TIMEOUT if stream_started else self._timeout_seconds
            raise ProviderError(
                f"Ollama timeout after {timeout_val:.0f}s ({phase}) "
                f"for model={model} at {self._endpoint}: {exc}"
            ) from exc

        if not token_count:
            log.warning("Ollama did not return token counts for model=%s  %s", model, trace_fields())

        on_done(full_text, token_count)

    # ── shared HTTP helpers ─────────────────────────────────────

    def _post_sync(self, model: str, payload: dict[str, object]) -> dict:
        """POST to /api/chat synchronously, return parsed JSON."""
        url = f"{self._endpoint}/api/chat"
        try:
            resp = httpx.post(url, json=payload, timeout=self._timeout_seconds)
            resp.raise_for_status()
        except httpx.ConnectError as exc:
            raise ProviderError(
                f"Cannot connect to Ollama at {self._endpoint}: {exc}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise ProviderError(
                f"Ollama returned HTTP {exc.response.status_code}: {exc.response.text[:200]}"
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderError(
                f"Ollama timeout after {self._timeout_seconds:.0f}s (sync) for model={model} "
                f"at {self._endpoint}: {exc}"
            ) from exc
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderError("Ollama returned invalid JSON.") from exc
        if not isinstance(data, dict):
            raise ProviderError("Ollama response must be a JSON object.")
        return data

    # ── packet-based API (Provider Contract Unification Sprint) ──

    def execute_packet(self, packet: TaskPacket) -> ProviderResult:
        """Execute a TaskPacket via POST /api/chat (sync)."""
        log.debug(
            "execute_packet: model=%s context_turns=%d max_tokens=%d  %s",
            packet.model_id, packet.context_turns, packet.max_output_tokens,
            trace_fields(),
        )
        if not packet.model_id:
            raise ProviderError("Ollama model not configured in TaskPacket")

        payload = self._build_payload(
            model=packet.model_id,
            system_prompt=packet.system_prompt,
            transcript=list(packet.transcript),
            context_turns=packet.context_turns,
            provider_config=packet.provider_config,
            max_output_tokens=packet.max_output_tokens,
            stream=False,
        )

        data = self._post_sync(packet.model_id, payload)
        self._last_output_tokens = data.get("eval_count")
        self._last_input_tokens = data.get("prompt_eval_count")
        message = data.get("message", {})
        content = message.get("content", "") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise ProviderError("Ollama returned invalid message content")
        eval_count = data.get("eval_count", 0)
        prompt_count = self._last_input_tokens
        done_reason = data.get("done_reason", "stop")
        if packet.metadata.get("bridge_auto"):
            done_reason = data.get("done_reason") if data.get("done") is True else None

        return ProviderResult(
            text=content,
            output_tokens=eval_count if eval_count else 0,
            input_tokens=prompt_count,
            finish_reason=done_reason,
        )

    def execute_packet_stream(
        self,
        packet: TaskPacket,
        on_token: Callable[[str], None],
        on_done: Callable[[str, int], None],
        stop_event: threading.Event,
    ) -> None:
        """Stream variant of execute_packet via POST /api/chat NDJSON."""
        log.debug(
            "execute_packet_stream: model=%s context_turns=%d  %s",
            packet.model_id, packet.context_turns, trace_fields(),
        )
        if not packet.model_id:
            raise ProviderError("Ollama model not configured in TaskPacket")

        self.generate_stream(
            model=packet.model_id,
            system_prompt=packet.system_prompt,
            transcript=list(packet.transcript),
            objective=packet.objective,
            context_turns=packet.context_turns,
            provider_config=packet.provider_config,
            max_output_tokens=packet.max_output_tokens,
            on_token=on_token,
            on_done=on_done,
            stop_event=stop_event,
            strict_terminal=packet.metadata.get("bridge_auto") is True,
        )
