"""
providers/base.py
─────────────────
Abstract base provider and shared task-prompt builder.
"""
from __future__ import annotations

import abc
import threading
from collections.abc import Callable
from typing import Final

from core.logging_config import get_logger
from core.provider_contract import ProviderResult, TaskPacket
from core.types import ProviderConfig, Turn

log = get_logger("base_provider")

MAX_CONTEXT_TURNS: Final[int] = 200


class BaseProvider(abc.ABC):
    """All LLM provider adapters implement this interface."""

    # Some SDKs omit usage and legacy callers receive a text-length estimate.
    # Strict accounting can inspect the measured value separately.
    _last_output_tokens: int | None = None

    def __init__(self, api_key: str) -> None:
        self._last_input_tokens: int | None = None
        self._last_finish_reason: str | None = None

    @abc.abstractmethod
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
        """Return (response_text, token_count)."""

    @abc.abstractmethod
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
    ) -> None:
        """Stream tokens, then call on_done(full_text, token_count)."""

    # ── Packet-based API (KERNEL-STAB-v1, Patch 6) ──────────────────────
    #
    # New methods accepting TaskPacket and returning ProviderResult.
    # Concrete (not abstract) with NotImplementedError default — subclasses
    # migrate incrementally. Existing generate()/generate_stream() callers
    # are unaffected.

    def execute_packet(self, packet: TaskPacket) -> ProviderResult:
        """Execute a TaskPacket and return a ProviderResult.

        Default raises NotImplementedError. Subclasses migrate to this
        API incrementally.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement execute_packet(). "
            "Use generate() or generate_stream() instead."
        )

    def execute_packet_stream(
        self,
        packet: TaskPacket,
        on_token: Callable[[str], None],
        on_done: Callable[[str, int], None],
        stop_event: threading.Event,
    ) -> None:
        """Stream variant of execute_packet().

        Default raises NotImplementedError.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement execute_packet_stream(). "
            "Use generate_stream() instead."
        )



def _render_transcript(turns: list[Turn]) -> str:
    if not turns:
        return "<empty transcript>"
    lines: list[str] = []
    for turn in turns:
        speaker = turn.speaker.value
        if turn.plugin_name:
            speaker = f"plugin:{turn.plugin_name}"
        lines.append(f"[{speaker}] {turn.text}")
    return "\n".join(lines)



def build_provider_prompt(
    *,
    provider_name: str,
    transcript: list[Turn],
    objective: str,
    context_turns: int,
) -> str:
    capped = min(context_turns, MAX_CONTEXT_TURNS)
    recent = transcript[-max(1, capped):]
    log.debug(
        "build_provider_prompt: provider=%s context_turns=%d capped=%d transcript_len=%d",
        provider_name, context_turns, capped, len(recent),
    )
    block = _render_transcript(recent)
    return (
        f"You are participating in Atticus, a multi-provider orchestration runtime.\n\n"
        f"Active provider node: {provider_name}\n"
        f"Shared objective:\n{objective}\n\n"
        "Transcript tail:\n"
        f"{block}\n\n"
        "Execution rules:\n"
        "- Continue the current task honestly and concretely.\n"
        "- Build on the existing transcript rather than restarting.\n"
        "- Do not claim code execution, file I/O, or tool use unless the transcript says it happened.\n"
        "- Keep the response self-contained and useful for the next provider."
    )
