# ATTICUS MPO / Meta-Cognition Progress Tracker

Updated: 2026-04-05
Branch: `refactor/2026-04-05-transcript-manager`
Plan Source: `MPO_META_COGNITION_ARCH_EXTENSION.md`
Parent Trackers:
- `STREAMING_HEADLESS_ARCH_PLAN.md`
- `STREAMING_HEADLESS_PROGRESS.md`
Status: Active tracker

---

## How This File Works

This tracker records execution progress for the ATTICUS MPO / meta-cognition extension.

Rules:
- this tracker is subordinate to the current streaming/headless stabilization sprint until that sprint clears review
- every subsystem gets explicit status, work log, round-robin state, and exit criteria
- no subsystem may be marked complete without Builder / Controller / Strategist-Auditor review entries

Status legend:
- `PLANNED`
- `ACTIVE`
- `BLOCKED`
- `REVIEW`
- `COMPLETE`

---

## MPO Program Board

| Subsystem | Name | Status | Owner | Notes |
|---|---|---:|---|---|
| 1 | Provider Kernel | REVIEW | Sprint B1 | B1.1-B1.4 complete: contracts, capabilities, profiles |
| 2 | Pattern / Loop Engine | PLANNED | Backlog | Versioned Pattern Packs |
| 3 | Routing + Consensus Engine | PLANNED | Backlog | Formal routing/vote/commit protocols |
| 4 | Memory Cell Engine | PLANNED | Backlog | Temporal, typed, lineage-aware cells |
| 5 | Packet Compiler | PLANNED | Backlog | Selective context injection |
| 6 | Telemetry + Bounded Self-Improvement | PLANNED | Backlog | Shadow-mode / gated deltas only |
| G | Gemma 4 + Ollama Integration Track | REVIEW | Sprint B3.1 | B3.1: Dynamic daemon compliance, /api/tags discovery, endpoint-based |

---

# Subsystem 1 — Provider Kernel

**Status:** PLANNED
**Goal:** Normalize all providers behind one canonical request/response contract.

## Scope
- canonical request envelope
- canonical response envelope
- capability registry
- provider-state ownership remains external to the provider runtime

## Work log
- 2026-04-05 — subsystem anchored from operator-provided MPO architecture note
- 2026-04-06 — Sprint B1: ProviderRequest + ProviderResponse contracts (core/provider_contract.py)
- 2026-04-06 — Sprint B1: ProviderCapabilities extended with 5 new flags (core/types.py)
- 2026-04-06 — Sprint B1: ProviderProfile type with cloud + local support
- 2026-04-06 — Sprint B1: 26 regression tests pass

## Round-robin
### Builder
- status: PASS
- notes:
  - B1.1-B1.4 complete: core/provider_contract.py + core/types.py extended

### Controller
- status: PASS
- notes:
  - provider kernel is the correct first MPO implementation target once current stabilization sprint is controlled

### Strategist/Auditor
- status: PASS
- notes:
  - provider-specific orchestration should be replaced with a canonical internal contract

## Exit criteria
- one internal request/response contract exists for all providers
- capability registry governs dispatch features

---

# Subsystem 2 — Pattern / Loop Engine

**Status:** PLANNED
**Goal:** Replace hard-coded orchestration loops with versioned Pattern Packs.

## Scope
- save/load/version/replay
- pause/resume
- trace export

## Work log
- 2026-04-05 — subsystem anchored from operator-provided MPO architecture note

## Round-robin
### Builder
- status: NOT_STARTED
- notes:

### Controller
- status: PASS
- notes:
  - loops should become declarative and versioned, not buried in ad hoc orchestrator logic

### Strategist/Auditor
- status: PASS
- notes:
  - pattern persistence is a major maintainability requirement

## Exit criteria
- pattern packs are persistable, replayable, and inspectable

---

# Subsystem 3 — Routing + Consensus Engine

**Status:** PLANNED
**Goal:** Formalize routing and consensus as explicit protocols.

## Scope
- routing classes
- vote collection
- contradiction checks
- canonicalization
- protocolized memory commit triggers

## Work log
- 2026-04-05 — subsystem anchored from operator-provided MPO architecture note

## Round-robin
### Builder
- status: NOT_STARTED
- notes:

### Controller
- status: PASS
- notes:
  - routing and consensus should become first-class protocol logic, not heuristics only

### Strategist/Auditor
- status: PASS
- notes:
  - consensus commits must be explicit and reviewable

## Exit criteria
- consensus classes exist
- memory-cell commit protocol exists

---

# Subsystem 4 — Memory Cell Engine

**Status:** PLANNED
**Goal:** Build typed, temporal, lineage-aware memory cells as a real subsystem.

## Scope
- cell extraction
- typing
- encoding/decoding
- dedupe
- supersession/conflict handling
- lineage and supercell assembly

## Work log
- 2026-04-05 — subsystem anchored from operator-provided MPO architecture note

## Round-robin
### Builder
- status: NOT_STARTED
- notes:

### Controller
- status: PASS
- notes:
  - temporal memory cells are now an explicit architectural requirement

### Strategist/Auditor
- status: PASS
- notes:
  - redundancy prevention and temporal awareness must be native, not bolted on later

## Exit criteria
- typed temporal memory cells exist
- dedupe/supersession logic exists
- lineage graph is tracked

---

# Subsystem 5 — Packet Compiler

**Status:** PLANNED
**Goal:** Selectively inject relevant context into provider requests.

## Scope
- retrieval policy
- cell-type filtering
- temporal filtering
- redundancy compression
- packet assembly
- provider-specific transcoding hook

## Work log
- 2026-04-05 — subsystem anchored from operator-provided MPO architecture note

## Round-robin
### Builder
- status: NOT_STARTED
- notes:

### Controller
- status: PASS
- notes:
  - packet compiler is the correct mechanism for selective memory injection

### Strategist/Auditor
- status: PASS
- notes:
  - packet compilation should prevent prompt bloat and uncontrolled context growth

## Exit criteria
- packet classes exist
- retrieval-to-packet path is explicit and testable

---

# Subsystem 6 — Telemetry + Bounded Self-Improvement

**Status:** PLANNED
**Goal:** Collect telemetry and propose bounded improvements without uncontrolled self-editing.

## Scope
- latency
- tool success rate
- schema adherence
- route success by task type
- retrieval precision
- duplicate-cell rejection
- operator correction frequency
- gated delta promotion only

## Work log
- 2026-04-05 — subsystem anchored from operator-provided MPO architecture note

## Round-robin
### Builder
- status: NOT_STARTED
- notes:

### Controller
- status: PASS
- notes:
  - telemetry may propose changes, but must not silently rewrite core behavior

### Strategist/Auditor
- status: PASS
- notes:
  - bounded self-improvement must remain policy-gated and shadow-tested

## Exit criteria
- telemetry produces candidate deltas only
- promotion path is gated and logged

---

# Integration Track G — Gemma 4 + Ollama

**Status:** PLANNED
**Goal:** Make local-first Gemma 4 and Ollama first-class parts of the ATTICUS MPO architecture.

## Scope
- native Ollama adapter
- OpenAI-compatible shim only as secondary compatibility path
- Gemma 4 profile family
- PromptTranscoder layer
- meta-cognition roles for Gemma 4 local

## Recommended profiles
- `ollama/gemma4-e2b`
- `ollama/gemma4-e4b`
- `ollama/gemma4-26b`
- `ollama/gemma4-31b`

## Work log
- 2026-04-05 — integration track anchored from operator-provided MPO architecture note
- 2026-04-05 — Gemma 4 designated as part of ATTICUS meta cognition engine

## Round-robin
### Builder
- status: NOT_STARTED
- notes:

### Controller
- status: PASS
- notes:
  - Gemma 4 should be integrated as a provider family plus meta-cognition role engine, not as a simple front-panel chat option

### Strategist/Auditor
- status: PASS
- notes:
  - native Ollama adapter is preferred for core runtime; compatibility shim should remain secondary

## Exit criteria
- Gemma 4 local runs as a first-class provider profile
- Ollama is a first-class local runtime path
- Gemma 4 participates in bounded meta-cognition roles

---

## Execution Order Constraint

The canonical MPO build order remains:
1. Provider Kernel
2. Ollama native adapter
3. Gemma 4 profile family + PromptTranscoder
4. Pattern / Loop Engine
5. Routing + Consensus Engine
6. Memory Cell Engine
7. Packet Compiler
8. Telemetry + bounded optimization

This order is logged here for future round-robin enforcement.

---

## Immediate Rule

No subsystem in this tracker should be marked ACTIVE until the current transcript stabilization sprint is moved to a controlled review gate in `STREAMING_HEADLESS_PROGRESS.md`.

---

## Next Update Rule

When MPO work begins:
1. update the affected subsystem section
2. append to that subsystem work log
3. update Builder / Controller / Strategist-Auditor statuses
4. only then change the Program Board status
