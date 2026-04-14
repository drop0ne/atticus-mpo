"""
core/provider_contract.py

Canonical ATTICUS-owned provider request and response contracts.

Sprint B1 — Provider Kernel Foundation

Design principles:
- ATTICUS owns conversation state, not the provider runtime.
- Providers are stateless workers from the orchestrator's perspective.
- All types are frozen/immutable dataclasses.
- No provider SDK imports — this is SDK-agnostic.
- Adapters translate between these contracts and vendor SDK types.

The contracts defined here are:
- ProviderRequest:  canonical request envelope
- ProviderResponse: canonical response envelope
- Supporting types:  Message, InferenceControls, ProviderTelemetry,
                     ProviderProfile, TaskType, FinishReason, etc.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from core.types import ProviderConfig, Turn

# -- Enums -----------------------------------------------------------------


class TaskType(StrEnum):
    """Task modes the Provider Kernel can dispatch."""
    CHAT = "chat"
    REASON = "reason"
    TOOL_CALL = "tool_call"
    EMBED = "embed"
    SUMMARIZE = "summarize"
    ROUTE_VOTE = "route_vote"


class FinishReason(StrEnum):
    """Normalized finish reasons across all providers."""
    STOP = "stop"
    LENGTH = "length"
    CONTENT_FILTER = "content_filter"
    TOOL_USE = "tool_use"
    ERROR = "error"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class WorkloadClass(StrEnum):
    """Provider workload classification for dispatch policy."""
    FLAGSHIP = "flagship"
    BALANCED = "balanced"
    FAST = "fast"
    CHEAP = "cheap"
    LOCAL = "local"
    EXPERIMENTAL = "experimental"


class QuantizationClass(StrEnum):
    """Quantization level for local model profiles."""
    NONE = "none"
    FP16 = "fp16"
    INT8 = "int8"
    INT4 = "int4"
    GGUF_Q4 = "gguf_q4"
    GGUF_Q5 = "gguf_q5"
    GGUF_Q8 = "gguf_q8"


# -- Message ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Message:
    """Single message in the canonical conversation format."""
    role: str
    content: str
    name: str | None = None
    tool_call_id: str | None = None


# -- Inference Controls ----------------------------------------------------


@dataclass(frozen=True, slots=True)
class InferenceControls:
    """Normalized sampling and generation parameters."""
    max_output_tokens: int = 1200
    temperature: float | None = None
    top_p: float | None = None
    presence_penalty: float | None = None
    frequency_penalty: float | None = None
    stop_sequences: tuple[str, ...] = ()


# -- B1.1: Provider Request ------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProviderRequest:
    """Canonical ATTICUS-owned provider request envelope.

    ATTICUS owns conversation state.  The provider receives this
    and returns a ProviderResponse.
    """
    task_type: TaskType = TaskType.CHAT
    model_id: str = ""
    messages: tuple[Message, ...] = ()
    system_prompt: str = ""
    controls: InferenceControls = field(default_factory=InferenceControls)
    stream: bool = False
    target_profile: str | None = None
    context_turns: int = 0
    tools: tuple[dict[str, object], ...] | None = None
    output_schema: dict[str, object] | None = None
    memory_context: dict[str, object] | None = None
    metadata: dict[str, object] = field(default_factory=dict)


# -- Telemetry -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProviderTelemetry:
    """Usage and performance telemetry from a provider call."""
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    latency_ms: float = 0.0
    model_id: str = ""
    provider_id: str = ""
    finish_reason: FinishReason = FinishReason.UNKNOWN


# -- B1.2: Provider Response -----------------------------------------------


@dataclass(frozen=True, slots=True)
class ProviderResponse:
    """Canonical ATTICUS-owned provider response envelope.

    Provider adapters translate SDK-specific responses into this contract.
    """
    content: str = ""
    telemetry: ProviderTelemetry = field(default_factory=ProviderTelemetry)
    success: bool = True
    error: str | None = None
    tool_calls: tuple[dict[str, object], ...] | None = None
    structured_data: dict[str, object] | None = None
    reasoning_summary: str | None = None
    consensus_vote: dict[str, object] | None = None


# -- B1.4: Provider Profile ------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProviderProfile:
    """Per-model-profile capability and metadata descriptor.

    Distinguishes provider_name (e.g. "openai", "ollama") from
    provider_profile (e.g. "gpt-4o", "gemma-4-27b").
    Supports both cloud and local providers.
    """
    # Identity
    profile_id: str
    provider_id: str
    model_family: str = ""
    display_name: str = ""

    # Capabilities
    supports_streaming: bool = True
    supports_system_messages: bool = True
    supports_tools: bool = False
    supports_images: bool = False
    supports_json_mode: bool = False
    supports_reasoning: bool = False
    supports_long_context: bool = False
    supports_embeddings: bool = False
    supports_audio_input: bool = False
    local_execution: bool = False

    # Limits
    context_window: int | None = None
    max_output_tokens: int | None = None

    # Workload classification
    workload_class: WorkloadClass = WorkloadClass.BALANCED

    # Local-model metadata (None for cloud)
    quantization: QuantizationClass | None = None
    vram_mb_min: int | None = None
    vram_mb_recommended: int | None = None
    ram_mb_min: int | None = None

    # Dispatch hints
    prompt_transcoder_id: str | None = None
    tool_calling_reliability: float | None = None
    supports_sampling: bool = True
    requires_developer_role: bool = False
    requires_mutually_exclusive_samplers: bool = False

    # Verified daemon model tag for local providers (e.g. "gemma4:e2b").
    # Distinct from profile_id (registry key). Populated only after live
    # daemon tag verification. None = unverified / cloud provider.
    runtime_model_id: str | None = None


# -- Packet Execution Types ------------------------------------------------
# Canonical execution envelope and result for the packet-based provider API.
# Replaces the positional-parameter pattern in generate()/generate_stream().


@dataclass(frozen=True, slots=True)
class TaskPacket:
    """Execution unit for the packet-based provider API.

    Carries conversation context, provider config, and dispatch metadata
    as a single frozen envelope.
    """

    system_prompt: str
    model_id: str = ""
    transcript: tuple[Turn, ...] = ()
    objective: str = ""
    max_output_tokens: int = 1200
    context_turns: int = 20
    provider_config: ProviderConfig = field(default_factory=ProviderConfig)
    stream: bool = False
    target_profile: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ProviderResult:
    """Normalized return type from packet execution."""

    text: str
    output_tokens: int
    input_tokens: int | None = None
    finish_reason: str | None = None
