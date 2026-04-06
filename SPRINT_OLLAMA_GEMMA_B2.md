# Sprint B2 — Ollama / Gemma Integration

Updated: 2026-04-06
Branch: feature/2026-04-06-ollama-gemma-b2
Base: feature/2026-04-06-provider-kernel-b1 (pending operator merge)
Status: REVIEW — awaiting B1 merge and operator authorization
Parent Documents:
- MPO_META_COGNITION_ARCH_EXTENSION.md
- MPO_META_COGNITION_PROGRESS.md
- SPRINT_PROVIDER_KERNEL_B1.md

## Sprint Intent

First local-runtime sprint. Implements the Ollama adapter and
Gemma 4 profile family against the Provider Kernel contracts
from Sprint B1.

## Planned Scope

### In scope
1. Native Ollama adapter implementing ProviderRequest/ProviderResponse
2. Gemma 4 provider-profile family definition
3. PromptTranscoder initial implementation
4. Local-runtime capability wiring
5. Bounded integration tests
6. Tracker updates

### Out of scope
- Pattern / Consensus / Memory / Packet / Telemetry subsystems
- UI changes beyond minimal provider dropdown support
- DB schema expansion
- Broad orchestration rewrite

## Merge Path

feature/2026-04-06-ollama-gemma-b2
  → release-candidate (operator merges)
    → release/stable (operator promotes)

Claude Code pushes to the feature branch only.
Operator manages all merges.

## Round-Robin

### Builder
- status: PASS
- notes:
  - B2.A: ProviderName.OLLAMA + Speaker.OLLAMA + AppConfig support in core/types.py
  - B2.B: Registry routing + capability entry in providers/registry.py
  - B2.C: Native OllamaProvider adapter in providers/ollama_provider.py (httpx, NDJSON stream)
  - B2.D: 4 Gemma 4 profiles in providers/gemma4_profiles.py
  - B2.E: PromptTranscoder with Gemma4Transcoder in providers/prompt_transcoder.py
  - B2.F: 31 tests in tests/test_b2_ollama.py
  - Fix: test_beta1_4 assertion updated for Multi-Model rename
  - 1128 passed, 2 failed (pre-existing), 26 skipped

### Controller
- status: NOT_STARTED

### Strategist/Auditor
- status: NOT_STARTED

## Definition of Done

1. Ollama adapter passes targeted tests
2. Gemma 4 profiles registered in capability model
3. PromptTranscoder handles at least one translation path
4. No regression in existing cloud provider behavior
5. Trackers updated, round-robin complete
