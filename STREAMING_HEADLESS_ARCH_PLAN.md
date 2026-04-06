# Streaming / Headless Architecture Plan

Updated: 2026-04-05
Branch: `refactor/2026-04-05-transcript-manager`
Status: Active architecture plan
Owner: Jake / ATTICUS operator

---

## Purpose

This document captures the full architecture plan for stabilizing transcript streaming and moving ATTICUS toward a clean headless-service core with thin UI wiring.

The immediate problems being solved are:
- OpenAI often appears as one buffered block instead of visibly streaming.
- Anthropic and Gemini stream more incrementally, but the live preview can duplicate headers or fragment output.
- Manual stop/cancel can lose already-received partial text.
- The current UI still performs fragile live preview replacement inside the Tk text widget.

---

## Ground Truth from Current Code

### Existing strengths
- `services/conversation_service.py` is already Tk-decoupled and emits queue messages for stream chunks and final results.
- `services/transcript_manager.py` already owns at most one pending streaming turn and can project a renderable pending `Turn`.
- `ui/app.py` already routes single-run start/chunk and bridge-path chunk handling through `TranscriptManager`.

### Current architectural weakness
- `ui/app.py` still performs live preview replacement by mutating the Tk `ScrolledText` widget directly.
- `_render_active_tail()` deletes from a stored string index (`_committed_end_index`) and then re-renders the pending turn into the widget.
- Single/manual mode and bridge mode still operate through different runtime event loops, even though both ultimately touch the same transcript display surface.

---

## Target End State

ATTICUS should converge on four clean layers:

1. **Headless runner**
   - one canonical execution spine
   - no Tk dependency
   - owns provider execution, stop/cancel, and event emission

2. **Normalized event stream**
   - one event envelope for manual single-run, bridge step, and bridge auto
   - all transcript updates arrive through the same schema

3. **Transcript state runtime**
   - one canonical transcript state owner
   - owns committed turns, pending stream, cancellation behavior, and persistence payload shape

4. **UI projection layer**
   - Tk renders state only
   - widget text is never the source of transcript truth

---

## Proposed Canonical Runtime Model

### A. Headless run session

Recommended long-term direction:
- adopt a single canonical headless execution spine
- either promote `WorkerSession` as the canonical runner or extract a shared runner beneath both `WorkerSession` and `ConversationService`

Responsibilities:
- provider invocation
- stream token/chunk reception
- turn lifecycle
- cancel/stop semantics
- completion/error emission

### B. Canonical event schema

Suggested envelope:

```python
@dataclass(slots=True)
class RunEvent:
    run_id: str
    turn_id: str
    provider: ProviderName
    kind: Literal[
        "run_started",
        "turn_started",
        "chunk",
        "turn_completed",
        "turn_cancelled",
        "turn_failed",
        "run_completed",
    ]
    text: str = ""
    input_tokens: int | None = None
    output_tokens: int | None = None
    error: str | None = None
    timestamp: str = now_iso()
```

Goals:
- eliminate the current split between `SessionEvent`-style polling and `WorkerMessage` dict handling
- make manual mode and bridge mode consume the same lifecycle semantics

### C. Canonical transcript state

Suggested promotion path:
- evolve `TranscriptManager` into a more formal transcript runtime state object

Responsibilities:
- committed turns
- one pending streaming turn
- partial chunk accumulation
- stop/cancel behavior
- finalization into durable transcript state
- projection helpers for UI render model and DB persistence

### D. Persistence discipline

Rules:
- live preview is memory-only until completion or explicit stop policy commits it
- DB writes must come from transcript state, not widget text
- canonical reload should be a pure projection of stored turns

---

## 7-Phase Program

### Phase 1 — Stabilize the Current Live Failure

Goal:
- stop duplicate live headers and unstable preview redraw now

Scope:
- replace `_committed_end_index` with a dedicated Tk mark
- redraw preview from stable boundary mark to `end-1c`
- ensure repeated chunk arrivals update one preview region in place

Success criteria:
- one header per live turn during streaming
- no duplicated preview blocks
- no regression in DB reload rendering

### Phase 2 — Unify Event Transport

Goal:
- remove the dual event dialects used by single/manual and bridge execution

Scope:
- define one normalized runtime event schema
- adapt current producers to emit that schema
- use a single downstream consumer contract

Success criteria:
- both single-run and bridge consume identical event envelopes

### Phase 3 — Promote Transcript State

Goal:
- stop treating `TranscriptManager` as a narrow UI helper

Scope:
- make transcript state the canonical owner of:
  - committed turns
  - pending turns
  - partial state
  - persistence payloads

Success criteria:
- UI and DB derive from the same transcript state object

### Phase 4 — Choose One Canonical Headless Runner

Goal:
- eliminate split runtime ownership

Scope:
- decide whether `WorkerSession` becomes the sole runner or whether a shared lower-level runner is extracted
- route manual single-run, bridge step, and bridge auto through the same execution spine

Success criteria:
- one canonical run lifecycle implementation

### Phase 5 — UI as Projection-Only Adapter

Goal:
- remove transcript semantics from Tk widget operations

Scope:
- UI subscribes to state/events only
- widget text becomes output surface only

Success criteria:
- no widget-derived transcript truth remains

### Phase 6 — Stop / Cancel Preservation

Goal:
- never lose already-received partial output

Recommended policy:
- **Option A**: retain and commit partial output on manual stop when non-empty

Scope:
- stop/cancel should preserve partial text if any has already been received
- empty pending streams may be discarded cleanly

Success criteria:
- manual stop after partial receipt retains visible and durable output

### Phase 7 — Rollout / Hardening / Round-Robin Review

Goal:
- validate the full architecture across providers and runtime modes

Scope:
- OpenAI / Anthropic / Gemini
- single/manual
- bridge step
- bridge auto
- stop/cancel
- DB reload parity
- round-robin review across build / audit / strategy roles

Success criteria:
- no mode-specific transcript corruption remains
- architectural decisions are recorded and reviewed

---

## Immediate Sprint Boundary

This full 7-phase plan is the destination.

The **current execution sprint** is intentionally restricted to:
- **Phase 1** — Tk preview stabilization
- **Phase 6** — retain partial output on stop/cancel

The remaining phases stay active in backlog and must be executed through subsequent controlled sprints.

---

## Sprint A — Current Execution Packet

### In scope now
- replace string index preview boundary with Tk mark
- normalize pending-stream completion through `TranscriptManager.finalize_stream(...)` when possible
- preserve partial output on manual stop if non-empty
- add regression tests for repeated preview chunk redraw and manual partial stop

### Out of scope now
- event bus unification
- canonical runner consolidation
- DB schema changes
- worker window redesign
- bridge engine redesign

---

## Acceptance Gates for the Full Program

### Functional
- single-run live stream renders one header block only
- OpenAI buffered delivery still lands cleanly when provider does not expose token-by-token updates
- Anthropic and Gemini stream without duplicate headers
- manual stop retains partial text when present
- DB reload matches committed transcript state

### Structural
- widget text is not a source of transcript truth
- all persistence comes from transcript state
- one canonical event model exists by the end of Phase 2
- one canonical runner exists by the end of Phase 4

### Governance
- every phase receives a round-robin review entry before being marked complete
- decisions and deviations are logged in markdown

---

## Round-Robin Requirement

Every phase must be reviewed through a round-robin pass before completion:
- **Builder pass** — implementation details and code changes
- **Controller pass** — architecture fit and integration check
- **Strategist/Auditor pass** — scope, regression, and governance review

Progress is tracked in `STREAMING_HEADLESS_PROGRESS.md`.

---

## Deferred Questions

These are intentionally deferred until later phases:
- Should `WorkerSession` become the sole canonical runner, or should a smaller shared runtime be extracted?
- Should interrupted partial turns gain explicit metadata in storage, or remain plain retained text for now?
- Should bridge execution be fully migrated onto the same headless session surface as manual runs, or should bridge remain a thin orchestration layer above the unified runner?

---

## Current Recommendation

Short-term:
- stabilize preview redraw
- preserve partial text on stop
- avoid broad architecture churn in the current sprint

Long-term:
- unify onto one headless runner, one event schema, one transcript state runtime, and one UI projection layer
