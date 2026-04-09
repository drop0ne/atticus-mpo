"""
services/meta_routing.py

Initial meta-cognition routing hook for internal background execution.

Sprint B3 — TRANSCRIPT ISOLATION GUARANTEED:
- Does NOT call ConversationService.add_*_turn()
- Does NOT call TranscriptManager.begin_stream() / finalize_stream()
- Does NOT inject turns into the operator-visible transcript
- Calls OllamaProvider.generate() directly, bypassing the transcript layer

The hook builds a ProviderRequest, calls the local Ollama provider,
and returns a structured routing decision. The calling service decides
what to do with the result.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from core.provider_contract import (
    InferenceControls,
    Message,
    ProviderRequest,
    TaskType,
)
from core.types import ProviderConfig

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RoutingDecision:
    """Result from the meta-routing hook."""

    summary: str = ""
    suggested_provider: str = ""
    confidence: float = 0.0
    raw_response: str = ""
    success: bool = True
    error: str | None = None


_META_SYSTEM_PROMPT = (
    "You are an internal routing advisor for the ATTICUS orchestrator. "
    "Given a conversation context, suggest which provider should handle "
    "the next turn and provide a brief reasoning summary. "
    "Respond in this format:\n"
    "PROVIDER: <provider_name>\n"
    "CONFIDENCE: <0.0-1.0>\n"
    "SUMMARY: <one sentence reasoning>\n"
)


def build_routing_request(
    context: str,
    *,
    model_id: str = "",
    max_tokens: int = 256,
) -> ProviderRequest:
    """Build a ProviderRequest for the meta-routing hook.

    This request targets the local Ollama provider and is designed
    for quick, low-latency internal advisory calls.
    """
    return ProviderRequest(
        task_type=TaskType.ROUTE_VOTE,
        model_id=model_id,
        messages=(
            Message(role="user", content=context),
        ),
        system_prompt=_META_SYSTEM_PROMPT,
        controls=InferenceControls(
            max_output_tokens=max_tokens,
            temperature=0.3,
        ),
        stream=False,
        target_profile="ollama/gemma4-e2b",
        metadata={"source": "meta_routing", "internal": True},
    )


def parse_routing_response(raw_text: str) -> RoutingDecision:
    """Parse a raw provider response into a structured RoutingDecision."""
    provider = ""
    confidence = 0.0
    summary = ""

    for line in raw_text.strip().splitlines():
        line = line.strip()
        if line.upper().startswith("PROVIDER:"):
            provider = line.split(":", 1)[1].strip().lower()
        elif line.upper().startswith("CONFIDENCE:"):
            try:
                confidence = float(line.split(":", 1)[1].strip())
            except (ValueError, IndexError):
                confidence = 0.0
        elif line.upper().startswith("SUMMARY:"):
            summary = line.split(":", 1)[1].strip()

    return RoutingDecision(
        summary=summary,
        suggested_provider=provider,
        confidence=min(max(confidence, 0.0), 1.0),
        raw_response=raw_text,
    )


def execute_routing_hook(
    context: str,
    *,
    endpoint: str = "http://localhost:11434",
    model_id: str = "gemma3:2b",
    max_tokens: int = 256,
) -> RoutingDecision:
    """Execute the meta-routing hook against the local Ollama provider.

    ISOLATION GUARANTEE:
    - Creates OllamaProvider directly (no ConversationService)
    - Does NOT touch TranscriptManager
    - Returns a RoutingDecision without side effects on the transcript

    If Ollama is not available, returns a safe error decision.
    """
    from providers.ollama_provider import OllamaProvider

    request = build_routing_request(context, model_id=model_id, max_tokens=max_tokens)

    provider = OllamaProvider(endpoint)

    try:
        text, token_count = provider.generate(
            model=model_id,
            system_prompt=request.system_prompt,
            transcript=[],
            objective="",
            max_output_tokens=max_tokens,
            context_turns=0,
            provider_config=ProviderConfig(temperature=0.3),
        )
        log.debug(
            "meta_routing: model=%s tokens=%d response_len=%d",
            model_id, token_count, len(text),
        )
        return parse_routing_response(text)

    except Exception as exc:  # DEBT-02: meta-routing hook — provider call failure must not crash routing
        log.warning("meta_routing hook failed: %s", exc)
        return RoutingDecision(
            success=False,
            error=str(exc),
        )
