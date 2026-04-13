"""
providers/contracts.py
──────────────────────
Canonical provider-kernel interface types.

These frozen dataclasses establish the vocabulary for provider
interaction beyond the legacy generate()/generate_stream() interface.
Complementary to core/provider_contract.py (which defines the
orchestration-layer envelopes ProviderRequest/ProviderResponse).

ATTICUS_MPO_KERNEL_STABILIZATION_SPRINT_v1, Patch 5.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from core.types import ProviderConfig, Turn


@dataclass(frozen=True, slots=True)
class ProviderFeatures:
    """Per-adapter capability flags."""

    streaming: bool = True
    system_messages: bool = True
    tools: bool = False
    structured_output: bool = False
    images: bool = False
    audio_input: bool = False
    embeddings: bool = False
    reasoning: bool = False
    local_execution: bool = False


@dataclass(frozen=True, slots=True)
class ModelProfile:
    """Lightweight model descriptor linking a model_id to runtime metadata."""

    provider_id: str
    model_id: str
    display_name: str
    features: ProviderFeatures
    context_window: int | None = None
    max_output_tokens: int | None = None
    tags: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TaskPacket:
    """Execution unit for the packet-based provider API.

    Carries a conversation context (turns), provider config, and
    dispatch metadata.  Replaces the positional-parameter pattern
    used by generate()/generate_stream().
    """

    system_prompt: str
    transcript: tuple[Turn, ...]
    objective: str
    max_output_tokens: int
    context_turns: int
    provider_config: ProviderConfig
    stream: bool = False
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ProviderResult:
    """Return type from packet execution."""

    text: str
    output_tokens: int
    input_tokens: int | None = None
    finish_reason: str | None = None
