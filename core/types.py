"""
core/types.py
─────────────
All shared domain types for Atticus v4.0 alpha.

Design principles:
- StrEnum for constrained string fields (Python 3.11+)
- slots=True dataclasses for memory efficiency
- SecretStr wrapper to prevent accidental key serialization/logging
- TypedDict discriminated union for worker queue messages
- cast/Any only at JSON deserialization boundary (justified)
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Final, Literal, NotRequired, TypedDict

SCHEMA_VERSION: Final[int] = 9
APP_VERSION: Final[str] = "v5.1.0b5"
FRAMEWORK_VERSION: Final[str] = "ATTICUS v6.4.1-HCII"


class Speaker(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    OLLAMA = "ollama"
    USER = "user"
    SYSTEM = "system"
    PLUGIN = "plugin"


class Role(StrEnum):
    ASSISTANT = "assistant"
    USER = "user"
    SYSTEM = "system"
    TOOL_RESULT = "tool_result"


class ProviderName(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    OLLAMA = "ollama"


class HeatLevel(StrEnum):
    """Symbolic temperature control — discrete safe states only."""
    LOW = "low"
    MID = "mid"
    HOT_SAFE = "hot_safe"


class TopPLevel(StrEnum):
    """Symbolic top_p control — discrete safe states only."""
    DEFAULT_OFF = "default_off"
    NARROW = "narrow"
    WIDE_SAFE = "wide_safe"


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    supports_streaming: bool = True
    supports_system_messages: bool = True
    supports_tools: bool = False
    supports_images: bool = False
    supports_json_mode: bool = False
    # B1.3: Extended capability flags for cloud + local providers.
    # Defaults preserve backward compatibility with existing usage.
    supports_reasoning: bool = False
    supports_long_context: bool = False
    supports_embeddings: bool = False
    supports_audio_input: bool = False
    local_execution: bool = False


class SecretStr:
    """
    Opaque wrapper for secrets.
    repr/str always return REDACTED.
    get_secret() is the explicit opt-in to the raw value.
    Never serialized by default.
    """

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def get_secret(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "SecretStr('**REDACTED**')"

    def __str__(self) -> str:
        return "**REDACTED**"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, SecretStr):
            return self._value == other._value
        return False

    def __bool__(self) -> bool:
        return bool(self._value)


def now_iso() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds")


@dataclass(slots=True)
class Turn:
    speaker: Speaker
    role: Role
    text: str
    created_at: str = field(default_factory=now_iso)
    token_count: int = 0
    session_id: str | None = None
    plugin_name: str | None = None
    visibility: str = "user"  # "user" = visible; "internal" = hidden unless debug
    cost_usd: float = 0.0
    # Runtime provenance derived from a verified Worker receipt, never deserialized from input.
    worker_origin: str = field(default="", repr=False, compare=False)

    def to_dict(self) -> dict[str, object]:
        return {
            "speaker": self.speaker.value,
            "role": self.role.value,
            "text": self.text,
            "created_at": self.created_at,
            "token_count": self.token_count,
            "session_id": self.session_id,
            "plugin_name": self.plugin_name,
            "visibility": self.visibility,
            "cost_usd": self.cost_usd,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Turn:
        return cls(
            speaker=Speaker(str(raw["speaker"])),
            role=Role(str(raw["role"])),
            text=str(raw["text"]),
            created_at=str(raw.get("created_at") or now_iso()),
            token_count=int(raw.get("token_count") or 0),
            session_id=str(raw["session_id"]) if raw.get("session_id") else None,
            plugin_name=str(raw["plugin_name"]) if raw.get("plugin_name") else None,
            visibility=str(raw.get("visibility") or "user"),
            cost_usd=float(raw.get("cost_usd") or 0.0),
        )


@dataclass(slots=True)
class PluginResult:
    plugin_name: str
    output: str
    success: bool
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    temperature: float = 0.7
    top_p: float = 1.0
    presence_penalty: float = 0.0
    frequency_penalty: float = 0.0
    temperature_enabled: bool = True
    top_p_enabled: bool = True
    heat_level: str = "mid"       # HeatLevel string value
    top_p_level: str = "default_off"  # TopPLevel string value

    def __post_init__(self) -> None:
        if not (0.0 <= self.temperature <= 2.0):
            raise ValueError(f"temperature must be in [0, 2], got {self.temperature}")
        if not (0.0 <= self.top_p <= 1.0):
            raise ValueError(f"top_p must be in [0, 1], got {self.top_p}")

    def to_dict(self) -> dict[str, float | bool | str]:
        return {
            "temperature": self.temperature,
            "top_p": self.top_p,
            "presence_penalty": self.presence_penalty,
            "frequency_penalty": self.frequency_penalty,
            "temperature_enabled": self.temperature_enabled,
            "top_p_enabled": self.top_p_enabled,
            "heat_level": self.heat_level,
            "top_p_level": self.top_p_level,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ProviderConfig:
        def _bool(key: str, default: bool) -> bool:
            value = raw.get(key, default)
            if isinstance(value, bool):
                return value
            return str(value).lower() in ("true", "1", "yes")

        def _sampling_value(key: str, default: float) -> float:
            value = raw.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
            return float(value or default)

        return cls(
            temperature=_sampling_value("temperature", 0.7),
            top_p=_sampling_value("top_p", 1.0),
            presence_penalty=float(raw.get("presence_penalty") or 0.0),
            frequency_penalty=float(raw.get("frequency_penalty") or 0.0),
            temperature_enabled=_bool("temperature_enabled", True),
            top_p_enabled=_bool("top_p_enabled", True),
            heat_level=str(raw.get("heat_level") or "mid"),
            top_p_level=str(raw.get("top_p_level") or "default_off"),
        )


@dataclass(frozen=True, slots=True)
class ProgramSettings:
    """
    Application configuration — frozen to prevent accidental mutation.

    API keys are SecretStr — never leaked in repr or logs.
    settings_to_storable_dict() is the single call site for persistence.

    DEBT-05 resolved: all collection fields are now tuples for full
    deep-immutability on this frozen dataclass.
    """

    openai_key: SecretStr = field(default_factory=lambda: SecretStr(""))
    anthropic_key: SecretStr = field(default_factory=lambda: SecretStr(""))
    gemini_key: SecretStr = field(default_factory=lambda: SecretStr(""))
    openai_model: str = "gpt-5.4"
    anthropic_model: str = "claude-sonnet-4-6"
    gemini_model: str = "gemini-2.5-flash"
    objective: str = (
        "Collaborate on AI tooling. "
        "Propose concrete software architecture, tradeoffs, and next steps."
    )
    openai_system_prompt: str = (
        "You are the OpenAI-side engineering partner. "
        "Be concrete, truthful, and implementation-focused."
    )
    anthropic_system_prompt: str = (
        "You are the Claude-side engineering partner. "
        "Be concrete, truthful, and implementation-focused."
    )
    gemini_system_prompt: str = (
        "You are the Gemini-side engineering partner. "
        "Be concrete, truthful, and implementation-focused."
    )
    starter_provider: ProviderName = ProviderName.OPENAI
    max_output_tokens: int = 1200
    context_turns: int = 20
    max_bridge_turns: int = 6
    stop_phrase: str = "[[STOP]]"
    openai_pcfg: ProviderConfig = field(
        default_factory=lambda: ProviderConfig(temperature=0.2, top_p=1.0, top_p_enabled=False)
    )
    anthropic_pcfg: ProviderConfig = field(
        default_factory=lambda: ProviderConfig(temperature=0.2, top_p=0.99, top_p_enabled=False)
    )
    gemini_pcfg: ProviderConfig = field(
        default_factory=lambda: ProviderConfig(temperature=0.2, top_p=0.95, top_p_enabled=False)
    )
    # B2: Ollama local provider
    ollama_endpoint: str = "http://localhost:11434"
    ollama_model: str = ""
    ollama_system_prompt: str = (
        "You are the local Ollama-side engineering partner. "
        "Be concrete, truthful, and implementation-focused."
    )
    ollama_pcfg: ProviderConfig = field(
        default_factory=lambda: ProviderConfig(temperature=0.7, top_p=0.95, top_p_enabled=False)
    )
    ollama_timeout_seconds: float = 360.0
    active_plugins: tuple[str, ...] = ()
    active_memory_cells: tuple[str, ...] = (
        "atticus_identity_v1",
        "atticus_governance_v1",
        "engineering_behavior_v1",
    )
    active_pack_id: str | None = "engineering_standard"
    enabled_providers: tuple[str, ...] = ("openai", "anthropic", "gemini")
    participant_order: tuple[str, ...] = ("openai", "anthropic", "gemini")
    turn_policy: str = "bridge"
    routing_mode: str = "round_robin"
    fallback_provider: ProviderName | None = None
    retry_failed_turn_once: bool = False
    stream: bool = True
    code_runner_enabled: bool = False
    max_spend_usd: float | None = None  # None = unlimited; config only, no enforcement
    provider_profiles: tuple[str, ...] = ()  # profile_id references; resolved at runtime

    def key_for(self, provider: ProviderName) -> SecretStr:
        if provider == ProviderName.OPENAI:
            return self.openai_key
        if provider == ProviderName.ANTHROPIC:
            return self.anthropic_key
        if provider == ProviderName.OLLAMA:
            return SecretStr(self.ollama_endpoint)
        return self.gemini_key

    def model_for(self, provider: ProviderName) -> str:
        if provider == ProviderName.OPENAI:
            return self.openai_model
        if provider == ProviderName.ANTHROPIC:
            return self.anthropic_model
        if provider == ProviderName.OLLAMA:
            return self.ollama_model
        return self.gemini_model

    def system_prompt_for(self, provider: ProviderName) -> str:
        if provider == ProviderName.OPENAI:
            return self.openai_system_prompt
        if provider == ProviderName.ANTHROPIC:
            return self.anthropic_system_prompt
        if provider == ProviderName.OLLAMA:
            return self.ollama_system_prompt
        return self.gemini_system_prompt

    def pcfg_for(self, provider: ProviderName) -> ProviderConfig:
        if provider == ProviderName.OPENAI:
            return self.openai_pcfg
        if provider == ProviderName.ANTHROPIC:
            return self.anthropic_pcfg
        if provider == ProviderName.OLLAMA:
            return self.ollama_pcfg
        return self.gemini_pcfg


@dataclass(frozen=True, slots=True)
class WorkerConfigOverride:
    """Optional per-worker configuration overrides.

    v5.0.0-alpha.2: Data structure only — not wired into WorkerSession,
    no factories, no child-worker spawning.  All fields are optional;
    None means "inherit from parent config."

    v5.0.0-beta.1.2: temperature field retained for backward compat;
    heat_level/top_p_level are the preferred symbolic controls.
    """

    system_prompt: str | None = None
    model_id: str | None = None
    provider: str | None = None
    temperature: float | None = None
    max_spend_usd: float | None = None
    heat_level: str | None = None       # HeatLevel string value
    top_p_level: str | None = None      # TopPLevel string value


@dataclass(slots=True)
class ProgramState:
    """Authoritative runtime state for the application process.

    Lifecycle:
    - Created ONCE at app boot.
    - Persists for the full process lifetime.
    - Session changes mutate fields inside this instance.
    - Never recreated per session.

    This class owns all transient runtime state that does NOT belong in
    ProgramSettings (which owns persisted configuration).
    """

    # ── Session identity ─────────────────────────────────────────────
    selected_session_id: str | None = None

    # ── Run state ────────────────────────────────────────────────────
    request_in_flight: bool = False
    stop_requested: bool = False
    auto_running: bool = False
    auto_remaining: int = 0
    last_provider: ProviderName | None = None

    # ── Counters ─────────────────────────────────────────────────────
    total_tokens: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_usd: float = 0.0
    total_tts_input_tokens: int = 0
    total_tts_cost_usd: float = 0.0

    # ── Status ───────────────────────────────────────────────────────
    status: str = "Idle"

    # ── Dirty / pending indicators ───────────────────────────────────
    settings_dirty: bool = False
    pending_save: bool = False

    # ── Bridge consensus tracking ────────────────────────────────────
    bridge_stop_providers: set[str] = field(default_factory=set)

    def reset_for_new_session(self) -> None:
        """Reset counters and run state for a new or loaded session."""
        self.total_tokens = 0
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.total_cost_usd = 0.0
        self.total_tts_input_tokens = 0
        self.total_tts_cost_usd = 0.0
        self.bridge_stop_providers.clear()
        self.request_in_flight = False
        self.stop_requested = False
        self.auto_running = False
        self.auto_remaining = 0

    def on_stop_requested(self) -> None:
        """Mark that a stop has been requested."""
        self.auto_running = False
        self.auto_remaining = 0
        self.stop_requested = True
        self.status = "Stopped."

    def mark_idle(self) -> None:
        """Clear request-in-flight and stop flags."""
        self.request_in_flight = False
        self.stop_requested = False
        if self.status.startswith("Requesting "):
            self.status = "Idle"


@dataclass(frozen=True, slots=True)
class SessionInfo:
    id: str
    name: str
    objective: str
    created_at: str
    updated_at: str
    active_pack_id: str | None = None
    total_tokens: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_usd: float = 0.0
    total_tts_cost_usd: float = 0.0
    total_tts_input_tokens: int = 0
    parent_session_id: str | None = None


@dataclass(frozen=True, slots=True)
class StoredMemoryCell:
    """Persisted agentic finding produced by a worker session.

    v5.0.1 memory-engine upgrade:
    - preserved alpha.3 thin cell fields for backward compatibility
    - adds compact reusable context for safer retrieval/rehydration
    - does NOT attempt to store full raw transcript context
    """

    id: str
    session_id: str
    content: str
    created_at: str = field(default_factory=now_iso)
    source_worker_id: str | None = None
    context_summary: str = ""
    context_scope: str = "session"
    context_tags: tuple[str, ...] = ()
    baseline_app_version: str = APP_VERSION
    baseline_framework_version: str = FRAMEWORK_VERSION
    active_pack_id: str | None = None
    parent_cell_id: str | None = None
    source_turn_start: int | None = None
    source_turn_end: int | None = None
    context_fingerprint: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.context_tags, tuple):
            object.__setattr__(self, "context_tags", tuple(str(tag) for tag in self.context_tags))
        if not self.context_summary.strip():
            summary = " ".join(self.content.strip().split())[:200]
            object.__setattr__(self, "context_summary", summary)
        if not self.context_scope.strip():
            object.__setattr__(self, "context_scope", "session")
        if not self.context_fingerprint:
            seed = "|".join([
                self.session_id,
                self.source_worker_id or "",
                self.created_at,
                self.content[:200],
                self.context_summary[:120],
                self.context_scope,
                ",".join(self.context_tags),
            ])
            object.__setattr__(
                self,
                "context_fingerprint",
                hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16],
            )


@dataclass(frozen=True, slots=True)
class PluginInfo:
    name: str
    description: str
    requires_code_runner: bool = False


def speaker_for_provider(provider: ProviderName) -> Speaker:
    if provider == ProviderName.OPENAI:
        return Speaker.OPENAI
    if provider == ProviderName.ANTHROPIC:
        return Speaker.ANTHROPIC
    if provider == ProviderName.OLLAMA:
        return Speaker.OLLAMA
    return Speaker.GEMINI


def settings_to_storable_dict(cfg: ProgramSettings) -> dict[str, object]:
    """Serialize ProgramSettings for JSON persistence. The only place raw key values are extracted."""
    return {
        "openai_key": cfg.openai_key.get_secret(),
        "anthropic_key": cfg.anthropic_key.get_secret(),
        "gemini_key": cfg.gemini_key.get_secret(),
        "openai_model": cfg.openai_model,
        "anthropic_model": cfg.anthropic_model,
        "gemini_model": cfg.gemini_model,
        "objective": cfg.objective,
        "openai_system_prompt": cfg.openai_system_prompt,
        "anthropic_system_prompt": cfg.anthropic_system_prompt,
        "gemini_system_prompt": cfg.gemini_system_prompt,
        "starter_provider": cfg.starter_provider.value,
        "max_output_tokens": cfg.max_output_tokens,
        "context_turns": cfg.context_turns,
        "max_bridge_turns": cfg.max_bridge_turns,
        "stop_phrase": cfg.stop_phrase,
        "openai_pcfg": cfg.openai_pcfg.to_dict(),
        "anthropic_pcfg": cfg.anthropic_pcfg.to_dict(),
        "gemini_pcfg": cfg.gemini_pcfg.to_dict(),
        "ollama_endpoint": cfg.ollama_endpoint,
        "ollama_model": cfg.ollama_model,
        "ollama_system_prompt": cfg.ollama_system_prompt,
        "ollama_pcfg": cfg.ollama_pcfg.to_dict(),
        "ollama_timeout_seconds": cfg.ollama_timeout_seconds,
        "active_plugins": list(cfg.active_plugins),
        "active_memory_cells": list(cfg.active_memory_cells),
        "active_pack_id": cfg.active_pack_id,
        "enabled_providers": list(cfg.enabled_providers),
        "participant_order": list(cfg.participant_order),
        "turn_policy": cfg.turn_policy,
        "routing_mode": cfg.routing_mode,
        "fallback_provider": cfg.fallback_provider.value if cfg.fallback_provider is not None else "",
        "retry_failed_turn_once": cfg.retry_failed_turn_once,
        "stream": cfg.stream,
        "code_runner_enabled": cfg.code_runner_enabled,
        "max_spend_usd": cfg.max_spend_usd,
        "provider_profiles": list(cfg.provider_profiles),
    }


def parse_optional_nonnegative_float(raw: object) -> float | None:
    """Parse a value as an optional non-negative float.

    Returns None for None, empty string, or blank.
    Raises ValueError for negative or non-numeric values.
    """
    if raw is None:
        return None
    if isinstance(raw, str):
        value = raw.strip()
        if value == "":
            return None
        parsed = float(value)
    elif isinstance(raw, (int, float)):
        parsed = float(raw)
    else:
        raise ValueError("max_spend_usd must be numeric or blank")
    if parsed < 0:
        raise ValueError("max_spend_usd must be non-negative")
    return parsed


def settings_from_dict(raw: dict[str, Any]) -> ProgramSettings:
    """Deserialize ProgramSettings from stored dict. Never raises on missing keys."""

    def _str(key: str, default: str = "") -> str:
        v = raw.get(key, default)
        return str(v) if v is not None else default

    def _int(key: str, default: int) -> int:
        try:
            return int(raw.get(key, default))
        except (TypeError, ValueError):
            return default

    def _bool(key: str, default: bool) -> bool:
        v = raw.get(key, default)
        if isinstance(v, bool):
            return v
        return str(v).lower() in ("true", "1", "yes")

    def _float(key: str, default: float) -> float:
        try:
            return float(raw.get(key, default))
        except (TypeError, ValueError):
            return default

    def _pcfg(key: str) -> ProviderConfig:
        v = raw.get(key)
        if isinstance(v, dict):
            return ProviderConfig.from_dict(v)
        return ProviderConfig(temperature=0.2, top_p_enabled=False)

    starter_raw = _str("starter_provider", ProviderName.OPENAI.value)
    try:
        starter = ProviderName(starter_raw)
    except ValueError:
        starter = ProviderName.OPENAI

    fallback_raw = _str("fallback_provider", "")
    try:
        fallback_provider = ProviderName(fallback_raw) if fallback_raw else None
    except ValueError:
        fallback_provider = None

    def _str_tuple(key: str, default: tuple[str, ...]) -> tuple[str, ...]:
        v = raw.get(key)
        if isinstance(v, (list, tuple)):
            return tuple(str(item) for item in v)
        return default

    try:
        max_spend = parse_optional_nonnegative_float(raw.get("max_spend_usd"))
    except (TypeError, ValueError):
        max_spend = None

    return ProgramSettings(
        openai_key=SecretStr(_str("openai_key")),
        anthropic_key=SecretStr(_str("anthropic_key")),
        gemini_key=SecretStr(_str("gemini_key")),
        openai_model=_str("openai_model", "gpt-5.4"),
        anthropic_model=_str("anthropic_model", "claude-sonnet-4-6"),
        gemini_model=_str("gemini_model", "gemini-2.5-flash"),
        objective=_str("objective", "Collaborate on AI tooling."),
        openai_system_prompt=_str("openai_system_prompt", ""),
        anthropic_system_prompt=_str("anthropic_system_prompt", ""),
        gemini_system_prompt=_str("gemini_system_prompt", ""),
        starter_provider=starter,
        max_output_tokens=_int("max_output_tokens", 1200),
        context_turns=_int("context_turns", 20),
        max_bridge_turns=_int("max_bridge_turns", 6),
        stop_phrase=_str("stop_phrase", "[[STOP]]"),
        openai_pcfg=_pcfg("openai_pcfg"),
        anthropic_pcfg=_pcfg("anthropic_pcfg"),
        gemini_pcfg=_pcfg("gemini_pcfg"),
        ollama_endpoint=_str("ollama_endpoint", "http://localhost:11434"),
        ollama_model=_str("ollama_model", ""),
        ollama_system_prompt=_str("ollama_system_prompt", ""),
        ollama_pcfg=_pcfg("ollama_pcfg"),
        ollama_timeout_seconds=_float("ollama_timeout_seconds", 360.0),
        active_plugins=_str_tuple("active_plugins", ()),
        active_memory_cells=_str_tuple(
            "active_memory_cells",
            ("atticus_identity_v1", "atticus_governance_v1", "engineering_behavior_v1"),
        ),
        active_pack_id=raw.get("active_pack_id", "engineering_standard") or None,
        enabled_providers=_str_tuple("enabled_providers", ("openai", "anthropic", "gemini")),
        participant_order=_str_tuple("participant_order", ("openai", "anthropic", "gemini")),
        turn_policy=_str("turn_policy", "bridge"),
        routing_mode=_str("routing_mode", "round_robin"),
        fallback_provider=fallback_provider,
        retry_failed_turn_once=_bool("retry_failed_turn_once", False),
        stream=_bool("stream", True),
        code_runner_enabled=_bool("code_runner_enabled", False),
        max_spend_usd=max_spend,
        provider_profiles=_str_tuple("provider_profiles", ()),
    )


class StreamChunkMessage(TypedDict):
    type: Literal["stream_chunk"]
    chunk: str


class ResultMessage(TypedDict):
    type: Literal["result"]
    provider: ProviderName
    text: str
    token_count: int
    input_token_count: NotRequired[int]


class StreamDoneMessage(TypedDict):
    type: Literal["stream_done"]
    provider: ProviderName
    text: str
    token_count: int
    input_token_count: NotRequired[int]


class ErrorMessage(TypedDict):
    type: Literal["error"]
    provider: ProviderName
    error: str


WorkerMessage = StreamChunkMessage | ResultMessage | StreamDoneMessage | ErrorMessage
