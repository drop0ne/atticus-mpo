# Sprint B1 — Provider Kernel Foundation

Updated: 2026-04-06
Branch: `release-candidate`
Status: ACTIVE
Parent Documents:
- `MPO_META_COGNITION_ARCH_EXTENSION.md`
- `MPO_META_COGNITION_PROGRESS.md`
- `STREAMING_HEADLESS_ARCH_PLAN.md`
- `STREAMING_HEADLESS_PROGRESS.md`
- `SPRINT_STREAMING_STABILIZATION_A1_CLOSEOUT_2026-04-06.md`

---

## Sprint Intent

Sprint B1 opens the next bounded execution phase after Sprint A1 closeout.

This sprint establishes the foundation for the ATTICUS Provider Kernel.
It does **not** attempt the full MPO subsystem build. It creates the canonical provider contract and the capability-normalization surface that later sprints will depend on.

---

## Why This Sprint Now

Sprint A1 is formally closed.
The MPO progress tracker names Provider Kernel as the correct first implementation target once stabilization clears review.

Therefore Sprint B1 is now the highest-value next sprint.

---

## Sprint Scope

### In scope
1. **Canonical provider request envelope**
   - define the internal request structure used across providers
   - make ATTICUS own conversation state, not the provider

2. **Canonical provider response envelope**
   - normalize provider outputs into one internal response structure
   - leave provider-specific formatting at the adapter boundary

3. **Capability registry normalization**
   - define/extend capability flags needed by cloud and local providers
   - ensure future local-first providers can be reasoned about by policy rather than ad hoc branching

4. **Provider profile groundwork**
   - document/prepare the concept of provider profiles as distinct from raw provider names
   - this is groundwork only, not full implementation of every provider family

5. **Ollama/Gemma technical landing plan**
   - define the bounded technical landing path for:
     - native Ollama adapter
     - Gemma 4 profile family
     - PromptTranscoder requirement
   - planning/spec scaffolding only in this sprint unless minor enabling code is required

6. **Round-robin tracker updates**
   - update the repo docs as work lands

### Out of scope
- full Ollama adapter implementation
- full Gemma 4 runtime implementation
- full Pattern / Loop Engine implementation
- Routing + Consensus implementation
- Memory Cell Engine implementation
- Packet Compiler implementation
- Telemetry subsystem implementation
- UI wiring for Gemma/Ollama beyond minimal config scaffolding if absolutely required
- DB schema expansion unless strictly necessary for provider kernel groundwork

---

## Sprint Goals

### Primary
- ATTICUS has a clearly defined Provider Kernel contract
- capability handling is normalized for future provider growth
- the repo has a concrete technical landing path for Ollama + Gemma 4 under the kernel model

### Secondary
- reduce future provider-specific branching
- stage later MPO subsystems on top of a cleaner provider surface

---

## Deliverables

1. provider-kernel design/implementation patch as appropriate
2. capability-registry normalization patch as appropriate
3. any minimal type/config changes needed for the kernel surface
4. tracker updates in:
   - `MPO_META_COGNITION_PROGRESS.md`
   - `STREAMING_HEADLESS_PROGRESS.md` only if cross-track note is needed
5. sprint log append or supplemental log for review cycle tracking

---

## Task Breakdown

### Task B1.1 — Canonical provider request contract
- define the provider-kernel request model
- separate ATTICUS-owned state from adapter-owned dispatch behavior

### Task B1.2 — Canonical provider response contract
- define normalized provider response model
- include room for content, tool calls, structured outputs, telemetry, and consensus-oriented payloads as needed

### Task B1.3 — Capability registry normalization
- define or expand capability flags required for:
  - tools
  - structured output
  - image/audio input
  - reasoning mode
  - long context
  - streaming
  - local execution

### Task B1.4 — Provider profile groundwork
- clarify distinction between provider name and provider profile
- stage support for future profiles such as local Ollama/Gemma without forcing a full implementation this sprint

### Task B1.5 — Ollama/Gemma landing plan
- record implementation-grounded landing plan for:
  - native Ollama adapter
  - OpenAI-compatible shim as secondary path only
  - Gemma 4 profile family
  - PromptTranscoder requirement

### Task B1.6 — Tracker hygiene
- update markdown trackers and sprint log after each meaningful review/implementation checkpoint

---

## Acceptance Criteria

### Functional / Structural
- canonical provider request contract exists
- canonical provider response contract exists
- capability registry is normalized or clearly extended
- the codebase is better prepared for local-first providers
- the repo contains an explicit technical landing path for Ollama + Gemma 4

### Governance
- Builder / Controller / Strategist-Auditor round-robin entries are present
- sprint stays bounded to Provider Kernel foundation and does not expand into full subsystem implementation

---

## Builder Packet Boundary

The Builder should treat this sprint as a **foundation sprint**, not a full feature landing sprint.

Permitted target areas:
- provider layer
- shared types/config needed for kernel normalization
- service-level provider dispatch surfaces if required
- markdown trackers

Non-permitted expansion:
- no full Gemma/Ollama runtime integration in B1
- no Pattern / Consensus / Memory / Packet / Telemetry implementation in B1
- no broad UI rewrite in B1

---

## Recommended Next Sprint After B1

If Sprint B1 reaches controlled review, the next likely sprint is:
- **Sprint B2 — Ollama Native Adapter + Gemma 4 Profile Family**

Candidate B2 scope:
- native Ollama adapter
- Gemma 4 profile family
- PromptTranscoder technical landing
- bounded local-runtime integration testing

---

## Round-Robin

### Builder
- status: PENDING
- notes:

### Controller
- status: PASS
- notes:
  - B1 is the correct next sprint after A1 closeout and matches the MPO execution order

### Strategist/Auditor
- status: PASS
- notes:
  - B1 correctly isolates Provider Kernel foundation from full Ollama/Gemma feature landing

---

## Definition of Done

Sprint B1 is done when:
1. Provider Kernel foundation work lands
2. capability normalization work lands
3. Ollama/Gemma landing path is explicitly documented for the next sprint
4. trackers are updated
5. the repo is ready to decide whether to promote Sprint B2
