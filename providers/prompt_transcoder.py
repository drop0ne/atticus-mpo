"""
providers/prompt_transcoder.py

PromptTranscoder scaffolding for model-family-specific prompt formatting.

Sprint B2 — initial implementation with Gemma 4 path.

The transcoder translates canonical ATTICUS Message objects into
the control-token format expected by specific model families.
"""
from __future__ import annotations

import abc

from core.provider_contract import Message


class PromptTranscoder(abc.ABC):
    """Base transcoder protocol.

    Each model family that requires non-standard prompt formatting
    provides a concrete subclass.
    """

    @abc.abstractmethod
    def transcode(self, messages: list[Message], system_prompt: str = "") -> str:
        """Translate canonical messages into model-family format."""


class Gemma4Transcoder(PromptTranscoder):
    """Gemma 4 control-token prompt formatter.

    Produces the Gemma chat format:
        <start_of_turn>user
        {content}<end_of_turn>
        <start_of_turn>model
        {content}<end_of_turn>
    """

    def transcode(self, messages: list[Message], system_prompt: str = "") -> str:
        parts: list[str] = []

        if system_prompt:
            parts.append(f"<start_of_turn>user\n{system_prompt}<end_of_turn>")

        for msg in messages:
            role = "model" if msg.role == "assistant" else "user"
            parts.append(f"<start_of_turn>{role}\n{msg.content}<end_of_turn>")

        # Add model turn start for generation
        parts.append("<start_of_turn>model\n")
        return "\n".join(parts)


class PassthroughTranscoder(PromptTranscoder):
    """No-op transcoder for models that use standard chat format."""

    def transcode(self, messages: list[Message], system_prompt: str = "") -> str:
        parts: list[str] = []
        if system_prompt:
            parts.append(f"[system] {system_prompt}")
        for msg in messages:
            parts.append(f"[{msg.role}] {msg.content}")
        return "\n".join(parts)


# ── Registry ─────────────────────────────────────────────────────────

_TRANSCODERS: dict[str, PromptTranscoder] = {
    "gemma4": Gemma4Transcoder(),
    "passthrough": PassthroughTranscoder(),
}


def get_transcoder(transcoder_id: str) -> PromptTranscoder:
    """Look up a transcoder by ID. Falls back to passthrough."""
    return _TRANSCODERS.get(transcoder_id, _TRANSCODERS["passthrough"])
