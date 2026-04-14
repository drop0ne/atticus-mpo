"""
providers/gemma4_profiles.py

Gemma 4 profile family definitions under the Ollama provider.

Sprint B2 — Gemma 4 is a profile family, NOT a top-level provider.
All profiles have provider_id="ollama".

Note: Ollama daemon tags are verified as "gemma4:*" (2026-04-14).
The canonical runtime dispatch mapping lives on ProviderProfile.runtime_model_id
in providers/registry.py. This file provides extended profile metadata
and a legacy tag dict for backward compatibility.
"""
from __future__ import annotations

from core.provider_contract import (
    ProviderProfile,
    WorkloadClass,
)

# ── Gemma 4 Profile Definitions ─────────────────────────────────────

GEMMA4_E2B = ProviderProfile(
    profile_id="ollama/gemma4-e2b",
    provider_id="ollama",
    model_family="gemma4",
    display_name="Gemma 4 2B (Edge)",
    supports_streaming=True,
    supports_system_messages=True,
    supports_tools=False,
    supports_images=False,
    local_execution=True,
    context_window=8_192,
    max_output_tokens=2_048,
    workload_class=WorkloadClass.FAST,
    vram_mb_min=1_500,
    vram_mb_recommended=3_000,
    prompt_transcoder_id="gemma4",
)

GEMMA4_E4B = ProviderProfile(
    profile_id="ollama/gemma4-e4b",
    provider_id="ollama",
    model_family="gemma4",
    display_name="Gemma 4 4B (Edge)",
    supports_streaming=True,
    supports_system_messages=True,
    supports_tools=False,
    supports_images=False,
    local_execution=True,
    context_window=8_192,
    max_output_tokens=4_096,
    workload_class=WorkloadClass.BALANCED,
    vram_mb_min=3_000,
    vram_mb_recommended=6_000,
    prompt_transcoder_id="gemma4",
)

GEMMA4_26B = ProviderProfile(
    profile_id="ollama/gemma4-26b",
    provider_id="ollama",
    model_family="gemma4",
    display_name="Gemma 4 26B",
    supports_streaming=True,
    supports_system_messages=True,
    supports_tools=False,
    supports_images=True,
    local_execution=True,
    context_window=8_192,
    max_output_tokens=8_192,
    workload_class=WorkloadClass.FLAGSHIP,
    vram_mb_min=16_000,
    vram_mb_recommended=24_000,
    prompt_transcoder_id="gemma4",
)

GEMMA4_31B = ProviderProfile(
    profile_id="ollama/gemma4-31b",
    provider_id="ollama",
    model_family="gemma4",
    display_name="Gemma 4 31B (Full)",
    supports_streaming=True,
    supports_system_messages=True,
    supports_tools=False,
    supports_images=True,
    supports_long_context=True,
    local_execution=True,
    context_window=128_000,
    max_output_tokens=8_192,
    workload_class=WorkloadClass.FLAGSHIP,
    vram_mb_min=20_000,
    vram_mb_recommended=32_000,
    prompt_transcoder_id="gemma4",
)

# ── Ollama model tags (VERIFIED from live `ollama list` 2026-04-14) ──
#
# NOT the authoritative runtime dispatch surface. The canonical
# runtime_model_id lives on ProviderProfile in providers/registry.py.
# This dict is retained for backward compatibility with test_b2_ollama.py.

GEMMA4_MODEL_TAGS: dict[str, str] = {
    "ollama/gemma4-e2b": "gemma4:e2b",
    "ollama/gemma4-e4b": "gemma4:e4b",
    "ollama/gemma4-26b": "gemma4:26b",
    "ollama/gemma4-31b": "gemma4:31b",
}

# ── Exported collections ─────────────────────────────────────────────

GEMMA4_PROFILES: tuple[ProviderProfile, ...] = (
    GEMMA4_E2B,
    GEMMA4_E4B,
    GEMMA4_26B,
    GEMMA4_31B,
)
