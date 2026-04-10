# ATTICUS Recovery Orchestration — Phase Checklists

Updated: 2026-04-10
Scope: `drop0ne/atticus-mpo` staged 7-phase recovery workflow
Audience: ChatGPT, Gemini, Claude Opus, Claude Code, operator

---

## Purpose

This file provides compact per-phase preflight checklists for the ATTICUS recovery workflow.

Use it when you need a fast, reality-checked review pass before handing a phase to the next role.

This file is intentionally shorter than the main prompt bundle.
It is meant to be used as a quick operational reference, not as a replacement for the full drop-ins.

---

## How to Use This File

For the active phase:

1. Read the packet for that phase.
2. Check the real codebase or diff.
3. Run the checklist for that phase.
4. Mark items as:
   - `YES`
   - `NO`
   - `UNDER ACTIVE VERIFICATION`
5. Do not hand off the phase as ready if any critical item is `NO`.

---

## Universal Preflight

Run these before every phase-specific checklist:

- [ ] Correct base branch confirmed
- [ ] Correct phase packet selected
- [ ] In-scope files inspected in current repo state
- [ ] Packet truth separated from repo truth
- [ ] Any mismatch explicitly stated
- [ ] Scope still narrow enough to preserve causality
- [ ] Protected surfaces remain protected
- [ ] Acceptance criteria can detect false completion
- [ ] Stop conditions are still valid

If any of these fail, stop and correct the packet before continuing.

---

## Phase 1 — Context Continuity Hotfix

### Core question
Does the provider actually receive loaded session history on first manual send?

### Checklist
- [ ] `ConversationService` ownership boundary inspected
- [ ] `WorkerSession` ownership boundary inspected
- [ ] Provider dispatch path inspected
- [ ] Turn typing / role preservation path inspected
- [ ] First-send continuity still appears broken in current code or diff
- [ ] Proposed fix is at the continuity boundary, not a cosmetic UI workaround
- [ ] Re-commit risk for old turns checked explicitly
- [ ] Acceptance criteria verify provider-visible history, not only UI-visible history

### Critical fail states
- [ ] Packet assumes continuity bug without checking real dispatch path
- [ ] Proposed fix would widen into persistence/schema change
- [ ] Packet cannot explain how duplicate durable commit is prevented

---

## Phase 2 — Result Contract Hardening

### Core question
Are mission-level results being treated like turn-level results anywhere real?

### Checklist
- [ ] Terminal-state handlers inspected
- [ ] Fallback handlers inspected
- [ ] `MissionResult` shape verified against current code
- [ ] Turn-result payload shape verified against current code
- [ ] Proposed fix addresses the contract boundary directly
- [ ] Patch is not just swallowing missing attributes silently
- [ ] Acceptance criteria prove terminal fallback cannot crash from contract mismatch

### Critical fail states
- [ ] Packet uses hand-wavy guards instead of defining the boundary clearly
- [ ] Packet widens into render cleanup or general UI rewrite
- [ ] Packet assumes old result shapes without checking current code

---

## Phase 3 — Live Transcript Render Repair

### Core question
Is the duplication symptom truly render-boundary only in the current code?

### Checklist
- [ ] Preview lifecycle inspected from begin-stream to finalize/cancel
- [ ] Pending vs committed ownership inspected
- [ ] Full rebuild vs append path inspected
- [ ] Stream completion ordering inspected
- [ ] Durable transcript behavior checked separately from visual behavior
- [ ] Proposed fix is render-boundary scoped
- [ ] Acceptance criteria prove one active preview and one final committed block

### Critical fail states
- [ ] Packet assumes render-only cause without checking state ownership
- [ ] Patch changes persistence behavior under the label of render repair
- [ ] Packet cannot distinguish preview duplication from durable duplication

---

## Phase 4 — Session Completion and Status Normalization

### Core question
Do all real completion paths restore correct final state?

### Checklist
- [ ] Loaded-session completion path inspected
- [ ] No-session completion path inspected
- [ ] Idle restoration path inspected
- [ ] Error/teardown interaction inspected
- [ ] Proposed fix normalizes lifecycle behavior rather than changing labels only
- [ ] Acceptance criteria prove no stale requesting/busy state remains

### Critical fail states
- [ ] Packet treats lifecycle issue as a cosmetic status-string issue
- [ ] Packet ignores no-session or error path behavior
- [ ] Packet widens into unrelated render or continuity work

---

## Phase 5 — Regression Net

### Core question
Do the tests directly protect the repaired seams?

### Checklist
- [ ] Continuity seeding is tested directly
- [ ] Role fidelity is tested directly
- [ ] No duplicate durable commit is tested directly
- [ ] Mission-result contract safety is tested directly
- [ ] Single-preview render behavior is tested directly
- [ ] Final status restoration is tested directly
- [ ] Any helper seams added are minimal and justified
- [ ] Tests would fail if stale bug patterns return

### Critical fail states
- [ ] Tests are broad/integrated but do not touch the real repaired seam
- [ ] Test-only changes mask runtime ambiguity instead of exposing it
- [ ] Regression coverage claim is made without a seam-level assertion

---

## Phase 6 — Architecture Simplification

### Core question
Which execution path is actually authoritative today?

### Checklist
- [ ] Current authoritative send path identified from current code
- [ ] Current authoritative render/state ownership path identified
- [ ] Overlapping paths named explicitly
- [ ] Proposed removals/demotions are within locked scope
- [ ] Earlier repaired behaviors are preserved
- [ ] Regression net remains passing after simplification
- [ ] Acceptance criteria define what “authoritative path” means concretely

### Critical fail states
- [ ] Simplification is based on remembered architecture, not current repo state
- [ ] Packet turns into open-ended redesign
- [ ] Earlier repaired seams are destabilized without detection

---

## Phase 7 — Governance Hardening and Promotion

### Core question
Do repo-visible governance rules really match how the team now works?

### Checklist
- [ ] Promotion criteria are explicit and repo-visible
- [ ] Completion evidence expectations are explicit and repo-visible
- [ ] Ledger status rules match actual workflow
- [ ] Packet flow matches actual review/build flow
- [ ] Volunteer onboarding path is clear without chat memory
- [ ] Proposed governance changes avoid runtime drift

### Critical fail states
- [ ] Governance docs look complete but still rely on chat memory
- [ ] Completion language is vague enough to allow false promotion
- [ ] Packet widens into general process redesign unrelated to recovery hardening

---

## Handoff Checklist

Before handing a phase to the next role, confirm:

- [ ] Phase still matches current repo reality
- [ ] Recommended path is explicit
- [ ] Unknowns are explicit
- [ ] Stop conditions are explicit
- [ ] Next role knows exactly what to check next

If any of these are missing, the handoff is incomplete.

---

## Success Condition

This file is working correctly if a reviewer can open it, identify the active phase, run the relevant checklist, and quickly determine whether the phase is actually ready to move forward.
