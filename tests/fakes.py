"""Deterministic fakes for provider integration tests."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from core.types import ProviderConfig, Turn
from providers.base import BaseProvider


@dataclass(slots=True)
class FakeProvider(BaseProvider):
    name: str
    stop_on_call: int | None = None
    stream_delay: float = 0.0
    chunk_size: int = 4

    def __post_init__(self) -> None:
        self._calls = 0

    def _next_text(self) -> str:
        self._calls += 1
        if self.stop_on_call is not None and self._calls == self.stop_on_call:
            return f"[[STOP]] {self.name} stop on call {self._calls}"
        return f"{self.name} call {self._calls}"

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
        del model, system_prompt, transcript, objective, max_output_tokens, context_turns, provider_config
        text = self._next_text()
        return text, max(1, len(text) // 4)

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
        on_token,
        on_done,
        stop_event: threading.Event,
    ) -> None:
        del model, system_prompt, transcript, objective, max_output_tokens, context_turns, provider_config
        text = self._next_text()
        chunks = [text[i : i + self.chunk_size] for i in range(0, len(text), self.chunk_size)]
        emitted: list[str] = []
        for chunk in chunks:
            if stop_event.is_set():
                break
            emitted.append(chunk)
            on_token(chunk)
            if self.stream_delay > 0:
                time.sleep(self.stream_delay)
        final_text = "".join(emitted)
        on_done(final_text, max(1, len(final_text) // 4))
