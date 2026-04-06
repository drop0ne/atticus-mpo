# Sprint B2 — Ollama / Gemma Integration

Updated: 2026-04-06
Branch: feature/2026-04-06-ollama-gemma-b2
Base: feature/2026-04-06-provider-kernel-b1
Status: STAGED (awaiting B1 merge + operator authorization)
Parent Documents:
- MPO_META_COGNITION_ARCH_EXTENSION.md
- MPO_META_COGNITION_PROGRESS.md
- SPRINT_PROVIDER_KERNEL_B1.md

## Sprint Intent

First real local-runtime sprint. Implements the Ollama adapter
and Gemma 4 profile family against the canonical Provider Kernel
contracts established in Sprint B1.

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

## Round-Robin

### Builder
- status: NOT_STARTED

### Controller
- status: NOT_STARTED

### Strategist/Auditor
- status: NOT_STARTED

## Definition of Done

Sprint B2 is done when:
1. Ollama adapter passes targeted tests
2. Gemma 4 profiles are registered in capability model
3. PromptTranscoder handles at least one translation path
4. No regression in existing cloud provider behavior
5. Trackers updated, round-robin complete
