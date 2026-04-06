# Streaming / Headless Progress Tracker

Updated: 2026-04-05
Branch: `refactor/2026-04-05-transcript-manager`
Plan Source: `STREAMING_HEADLESS_ARCH_PLAN.md`
Status: Active tracker

---

## How This File Works

This tracker records progress for the full 7-phase streaming/headless architecture program.

Rules:
- every phase gets its own section
- every phase is updated as work progresses
- every phase requires a round-robin review before being marked complete
- completion must record what changed, what was verified, and what remains

Round-robin roles:
- **Builder** — implementation details / patch summary
- **Controller** — integration and architecture fit
- **Strategist/Auditor** — scope, regression, and governance review

Status legend:
- `PLANNED`
- `ACTIVE`
- `BLOCKED`
- `REVIEW`
- `COMPLETE`

---

## Program Board

| Phase | Name | Status | Owner | Notes |
|---|---|---:|---|---|
| 1 | Stabilize Current Live Failure | ACTIVE | Current sprint | Tk preview boundary + duplicate live header fix |
| 2 | Unify Event Transport | PLANNED | Backlog | One normalized runtime event schema |
| 3 | Promote Transcript State | PLANNED | Backlog | Canonical transcript runtime beyond helper scope |
| 4 | Choose One Canonical Headless Runner | PLANNED | Backlog | Single execution spine |
| 5 | UI as Projection-Only Adapter | PLANNED | Backlog | Widget no longer owns transcript semantics |
| 6 | Stop / Cancel Preservation | ACTIVE | Current sprint | Retain partial output on manual stop |
| 7 | Rollout / Hardening / Round-Robin Closure | PLANNED | Backlog | Cross-provider / cross-mode hardening |

---

# Phase 1 — Stabilize Current Live Failure

**Status:** ACTIVE
**Goal:** Stop duplicate headers and unstable live redraw in single/manual mode.

## Scope
- replace string preview boundary with dedicated Tk mark
- redraw only the preview region
- ensure repeated chunk arrivals update one visible live turn in place

## Current findings
- current live preview replacement still happens in `ui/app.py`
- duplicate header failure is visible in single/manual mode
- bridge mode and DB reload are cleaner baselines

## Work log
- 2026-04-05 — Phase opened and scoped
- 2026-04-05 — architecture plan captured in markdown
- 2026-04-06 — A1.2: stale preview cleanup in `_render_transcript()` (`ui/app.py:893-897`)
- 2026-04-06 — A1.5: 10 regression tests added to `tests/test_transcript_manager.py`
- 2026-04-06 — recovery re-land: original edits lost during branch switch, re-applied from validated conversation history

## Round-robin
### Builder
- status: PASS
- notes:
  - A1.2 stale preview cleanup landed at `ui/app.py:893-897`
  - 31/31 transcript manager tests pass (21 existing + 10 new A1.5)
  - recovery: original working-tree edits lost during branch switch, re-applied and committed

### Controller
- status: PASS
- notes:
  - current sprint must stay restricted to stabilization work

### Strategist/Auditor
- status: PASS
- notes:
  - full 7-phase program accepted, but current execution must remain bounded

## Exit criteria
- one header block per live pending turn
- repeated chunk redraw grows body in place
- no regression in bridge mode or DB reload

---

# Phase 2 — Unify Event Transport

**Status:** PLANNED
**Goal:** Replace split event dialects with one normalized runtime event model.

## Scope
- define one event envelope
- adapt manual and bridge runtimes to emit the same schema
- reduce downstream branching in UI/service consumers

## Work log
- 2026-04-05 — deferred to later sprint

## Round-robin
### Builder
- status: NOT_STARTED
- notes:

### Controller
- status: NOT_STARTED
- notes:

### Strategist/Auditor
- status: NOT_STARTED
- notes:

## Exit criteria
- single/manual and bridge consume one event schema

---

# Phase 3 — Promote Transcript State

**Status:** PLANNED
**Goal:** Make transcript state the canonical runtime owner for committed + pending turns.

## Scope
- evolve beyond a narrow helper model
- unify state used for display, finalization, and persistence payload generation

## Work log
- 2026-04-05 — deferred to later sprint

## Round-robin
### Builder
- status: NOT_STARTED
- notes:

### Controller
- status: NOT_STARTED
- notes:

### Strategist/Auditor
- status: NOT_STARTED
- notes:

## Exit criteria
- one transcript runtime state object powers UI and persistence

---

# Phase 4 — Choose One Canonical Headless Runner

**Status:** PLANNED
**Goal:** Eliminate the split execution spine.

## Scope
- decide whether `WorkerSession` becomes the sole runner or a shared lower-level runtime is extracted
- route manual, bridge step, and bridge auto through one lifecycle implementation

## Work log
- 2026-04-05 — deferred to later sprint

## Round-robin
### Builder
- status: NOT_STARTED
- notes:

### Controller
- status: NOT_STARTED
- notes:

### Strategist/Auditor
- status: NOT_STARTED
- notes:

## Exit criteria
- one canonical runner exists

---

# Phase 5 — UI as Projection-Only Adapter

**Status:** PLANNED
**Goal:** Remove transcript semantics from widget mutation logic.

## Scope
- Tk subscribes to state/events only
- no widget-derived transcript truth remains

## Work log
- 2026-04-05 — deferred to later sprint

## Round-robin
### Builder
- status: NOT_STARTED
- notes:

### Controller
- status: NOT_STARTED
- notes:

### Strategist/Auditor
- status: NOT_STARTED
- notes:

## Exit criteria
- UI is a pure projection layer for transcript state

---

# Phase 6 — Stop / Cancel Preservation

**Status:** ACTIVE
**Goal:** Retain partial text that has already been received when manual stop/cancel occurs.

## Scope
- commit non-empty partial output on manual stop
- discard empty pending streams cleanly
- avoid DB schema change in this sprint

## Recommended policy
- **Option A** — commit partial output on stop when non-empty

## Work log
- 2026-04-05 — Phase opened and restricted to current sprint
- 2026-04-06 — A1.4: partial-stop retention in `_finish_session_send()` (`ui/app.py:1378-1388`)
- 2026-04-06 — A1.4: `pending_text` property added to TranscriptManager (`services/transcript_manager.py:137-142`)
- 2026-04-06 — A1.5: partial-stop and empty-stop regression tests added
- 2026-04-06 — recovery re-land: original edits lost during branch switch, re-applied from validated conversation history

## Round-robin
### Builder
- status: PASS
- notes:
  - A1.4 partial-stop retention landed at `ui/app.py:1378-1388`
  - `pending_text` property at `services/transcript_manager.py:137-142`
  - TestPartialStopRetention (2 tests) + TestEmptyStopDiscard (2 tests) pass
  - recovery: original working-tree edits lost during branch switch, re-applied and committed

### Controller
- status: PASS
- notes:
  - preserve partial text now; richer metadata can wait

### Strategist/Auditor
- status: PASS
- notes:
  - cancellation data-loss is operator-visible and must be fixed in this sprint

## Exit criteria
- stopping after partial receipt preserves visible transcript content
- stopping before first chunk does not create empty assistant turns

---

# Phase 7 — Rollout / Hardening / Round-Robin Closure

**Status:** PLANNED
**Goal:** Verify the full program across providers and runtime modes.

## Scope
- cross-provider verification
- cross-mode verification
- final round-robin closure for all phases

## Work log
- 2026-04-05 — deferred to later sprint

## Round-robin
### Builder
- status: NOT_STARTED
- notes:

### Controller
- status: NOT_STARTED
- notes:

### Strategist/Auditor
- status: NOT_STARTED
- notes:

## Exit criteria
- OpenAI / Anthropic / Gemini verified
- single/manual / bridge step / bridge auto verified
- stop/cancel and DB reload parity verified
- all phases reviewed and closed

---

## Next Update Rule

When work happens:
1. update the matching phase section
2. append to that phase's work log
3. update the round-robin subsection
4. only then change the phase status on the program board
