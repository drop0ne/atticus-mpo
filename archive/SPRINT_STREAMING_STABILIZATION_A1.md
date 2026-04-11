# Sprint A1 — Streaming Stabilization / Stop-Preserve

Updated: 2026-04-05
Branch: `refactor/2026-04-05-transcript-manager`
Status: ACTIVE
Parent Documents:
- `STREAMING_HEADLESS_ARCH_PLAN.md`
- `STREAMING_HEADLESS_PROGRESS.md`
- `MPO_META_COGNITION_ARCH_EXTENSION.md`
- `MPO_META_COGNITION_PROGRESS.md`

---

## Sprint Intent

This sprint converts the current workload into one bounded execution packet.

It is intentionally restricted to the active operator-visible failures in transcript/runtime behavior:
- duplicate or fragmented live streaming blocks
- unstable single/manual live preview
- loss of partial text on manual stop/cancel
- inconsistent pending-turn finalization path

This sprint does **not** attempt the full MPO refactor or Gemma/Ollama integration yet.
Those are staged in backlog and remain gated by the current stabilization requirement.

---

## Why This Sprint First

Current trackers already establish:
- Phase 1 (stabilize live failure) is ACTIVE
- Phase 6 (stop/cancel preservation) is ACTIVE
- all MPO subsystems remain PLANNED and must not be activated before stabilization reaches controlled review

Therefore the highest-value sprint is:
- fix transcript/runtime instability first
- preserve operator-visible output first
- reduce architectural churn during active UI failure

---

## Sprint Scope

### In scope
1. **Tk preview boundary stabilization**
   - replace string preview boundary logic with a dedicated Tk mark
   - ensure `_render_active_tail()` rewrites only the preview region

2. **Pending stream finalization normalization**
   - route normal single/manual stream completion through `TranscriptManager.finalize_stream(...)` when pending exists
   - use direct fallback only when no pending turn exists

3. **Manual stop partial preservation**
   - commit partial output on stop when non-empty
   - discard empty pending streams cleanly

4. **Regression coverage**
   - repeated chunk redraw
   - stop after partial chunk receipt
   - stop before first chunk
   - no visible duplicate live headers

5. **Round-robin log updates**
   - update repo trackers as work lands

### Out of scope
- event schema unification
- single canonical runner consolidation
- Provider Kernel implementation
- Ollama runtime adapter
- Gemma 4 provider family implementation
- Pattern / Loop Engine implementation
- Routing + Consensus Engine implementation
- Memory Cell Engine implementation
- Packet Compiler implementation
- Telemetry subsystem implementation
- DB schema change unless absolutely required by bugfix scope

---

## Sprint Goals

### Primary
- single/manual mode no longer duplicates headers during live streaming
- live preview is visually stable across repeated chunk arrivals
- manual stop preserves already-received non-empty partial text

### Secondary
- committed and pending transcript paths become more consistent
- the current runtime gets closer to the headless/projection design without attempting the full rewrite yet

---

## Deliverables

1. patch to `ui/app.py`
2. any minimal corresponding patch to `services/transcript_manager.py` if needed
3. regression tests for preview redraw + partial stop preservation
4. tracker updates in:
   - `STREAMING_HEADLESS_PROGRESS.md`
   - optionally `MPO_META_COGNITION_PROGRESS.md` only for backlog note linkage, not active subsystem promotion

---

## Task Breakdown

### Task A1.1 — Stable committed boundary
- introduce a dedicated Tk mark for the committed transcript boundary
- place/update it after canonical committed renders
- ensure preview deletes from the mark to `end-1c`

### Task A1.2 — Safe active-tail redraw
- make `_render_active_tail()` replace the preview region in place
- prevent repeated header accumulation on chunk updates

### Task A1.3 — Finalize through TranscriptManager
- use `TranscriptManager.finalize_stream(...)` for normal single/manual completion when a pending stream exists
- ensure pending state is cleared properly after completion

### Task A1.4 — Partial-stop retention
- add manual-stop intent flagging
- preserve non-empty pending text on stop
- avoid empty assistant-turn creation when no content arrived

### Task A1.5 — Regression tests
- one pending header only under 3+ chunk redraw
- partial stop commits text
- empty stop creates no blank turn
- bridge and DB reload remain non-regressed

### Task A1.6 — Tracker hygiene
- update progress docs after implementation/review
- preserve round-robin structure

---

## Acceptance Criteria

### Functional
- one header block per live pending turn
- repeated live chunk arrival grows one body block in place
- stopping after partial receipt preserves content in transcript
- stopping before first chunk does not create empty assistant turns
- DB reload still renders clean transcript state

### Non-regression
- bridge mode remains behaviorally intact
- canonical render path remains intact
- no provider-specific widget hacks are added

### Governance
- Builder / Controller / Strategist-Auditor round-robin notes recorded before sprint closure

---

## Builder Packet Boundary

The Builder should treat this sprint as a **bounded repair + hardening sprint**, not an architecture rewrite.

Permitted target files:
- `ui/app.py`
- `services/transcript_manager.py` (only if necessary)
- relevant tests
- progress markdown trackers

Non-permitted expansion:
- no new provider subsystem work in this sprint
- no Gemma/Ollama adapter implementation in this sprint
- no Pattern Pack runtime work in this sprint

---

## Backlog Hand-off After Sprint A1

If Sprint A1 reaches controlled review, the next recommended sprint is:
- **Sprint B1 — Provider Kernel foundation**

Candidate B1 scope:
- canonical provider request/response contract
- capability registry normalization
- start of Ollama-native adapter design
- Gemma 4 profile-family technical landing plan

This backlog hand-off is tracked in `MPO_META_COGNITION_PROGRESS.md`.

---

## Round-Robin

### Builder
- status: PASS
- notes:
  - A1.2: stale preview cleanup in `_render_transcript()` — `ui/app.py:893-897`
  - A1.4: partial-stop retention in `_finish_session_send()` — `ui/app.py:1378-1388`
  - A1.4: `pending_text` property — `services/transcript_manager.py:137-142`
  - A1.5: 10 regression tests — `tests/test_transcript_manager.py`
  - commit hygiene recovery: original working-tree edits lost during branch switch, re-applied from validated conversation history and committed atomically

### Controller
- status: PASS
- notes:
  - sprint scope correctly matches active workload and current execution constraints

### Strategist/Auditor
- status: PASS
- notes:
  - sprint is correctly bounded to stabilization and data-retention fixes before MPO subsystem activation

---

## Definition of Done

Sprint A1 is done when:
1. implementation lands
2. regression tests pass
3. progress trackers are updated
4. round-robin review notes are present
5. the repo is ready to decide whether to promote Sprint B1 (Provider Kernel foundation)
