# ATTICUS Recovery Program

Updated: 2026-04-09
Baseline: release-candidate
Program Type: staged repo recovery and stabilization
Status: active planning baseline

---

## Why This Program Exists

This repository is no longer in a state where the safest path is to keep applying ad-hoc hotfixes against whatever branch happens to be nearby.

Several failure classes have overlapped at the same time:

1. **Context continuity is broken** for manual `WorkerSession` sends. The UI can show a loaded conversation transcript while the provider receives little or none of that history.
2. **Live transcript rendering has a separate presentation defect** that can visually duplicate or "tattoo" stream output during generation even when persistence looks correct.
3. **Terminal fallback handling has had contract mismatches** between mission-level result objects and per-turn UI assumptions.
4. **Branch contamination has already been observed.** Stale hotfix branches reintroduced old `ui/app.py` behavior that had already been fixed elsewhere.
5. **The runtime still has multiple overlapping control spines** (`WorkerSession`, older service queue paths, and legacy loop-era surfaces), which increases the chance that small fixes restore one path while silently destabilizing another.

For volunteer engineers, the practical meaning is simple:

- If we patch too many layers at once, we lose causality.
- If we do not track what is fixed and what is only hypothesized, regressions come back.
- If we do not promote one clean baseline after each phase, every later bug report becomes harder to trust.

This program exists to turn a drifting multi-bug situation into a controlled sequence of small, testable, auditable repair packets.

---

## Engineering Rationale (Volunteer-Friendly)

Think of the repo as having three different kinds of problems mixed together:

### 1. Actual logic bugs
Example: the provider not receiving session history even though the UI shows it.

These need code changes.

### 2. Contract bugs between layers
Example: UI code expecting `MissionResult` to behave like a turn result.

These need interface hardening and regression tests.

### 3. Process bugs
Example: a stale branch reintroducing old code and confusing the real state of the baseline.

These need branch discipline, explicit baselines, and a ledger that records what is complete.

Without a written recovery program, volunteers will naturally try to be helpful by fixing what they see in front of them. In a codebase like this, that often makes things worse because the bug they are looking at may be downstream of a more fundamental break. This document exists to keep everyone repairing the same machine in the same order.

---

## Recovery Strategy

The repo should be repaired in **locked phases**, not in one broad rewrite.

Each phase becomes the baseline for the next phase only after all gates pass:

- `pytest`
- `ruff check .`
- `mypy .`

No later phase should start until the current phase has a clear pass/fail state and is logged in `RECOVERY_LEDGER.md`.

---

## Phase 0 — Rebaseline and Branch Hygiene

### Goal
Restore a trustworthy starting point and stop using contaminated hotfix branches as build bases.

### Why this phase is required
If the repo baseline is not trusted, every later fix becomes ambiguous. A branch can appear to fix one issue while quietly reintroducing two older ones.

### Scope
- Confirm `release-candidate` is the active clean baseline.
- Freeze contaminated hotfix branches as non-authoritative.
- Verify Sprint B is already present and should not be re-run.

### DoD
- New branches originate from `release-candidate` only.
- Recovery work does not branch from contaminated hotfix lines.
- Sprint B surfaces are treated as verify/no-regress only.

---

## Phase 1 — Context Continuity Hotfix

### Goal
Ensure manual `WorkerSession` sends receive the loaded `ConversationService` transcript before the first provider call.

### Why this phase is required
Right now the UI can truthfully show history while the provider operates as if the session is nearly empty. That is one of the most dangerous classes of application bug because it creates false operator confidence.

### Scope
- Seed `WorkerSession` with the canonical transcript from `ConversationService`.
- Preserve role fidelity (`user`, `assistant`, `system`).
- Replace lossy string-only handoff at the continuity boundary with typed turn handoff.

### Constraints
- Injected history must be read-only context only.
- Old turns must not be re-committed as new turns.
- Do not widen into transcript rendering changes unless evidence forces it.

### DoD
- Loaded session history is present in the first manual provider call.
- Role fidelity is preserved end-to-end.
- No duplicate durable commit of old turns occurs.

---

## Phase 2 — Result Contract Hardening

### Goal
Remove UI assumptions that mistake mission-level results for per-turn results.

### Why this phase is required
A mission summary object and a turn result object are not the same thing. If the UI treats them as interchangeable, terminal-state crashes become likely.

### Scope
- Harden terminal fallback paths.
- Use only guaranteed mission-level fields in mission-result UI rendering.
- Add a thin UI-safe summary seam if necessary.

### DoD
- No UI path relies on non-guaranteed `MissionResult` attributes.
- Terminal fallback cannot crash on mission-summary objects.

---

## Phase 3 — Live Transcript Render Repair

### Goal
Stop live preview duplication without changing persistence semantics.

### Why this phase is required
Operators need to trust what they see while a model is generating. A render-layer defect can make the product look like it is corrupting turns even when the database is correct.

### Scope
- Instrument render boundary behavior.
- Verify committed mark placement and stream-tail deletion semantics.
- Fix the presentation layer only.

### Constraints
- No persistence changes.
- No schema changes.
- No speculative rewrites of transcript architecture.

### DoD
- One live preview block during streaming.
- One final committed assistant block after completion.
- No repeated preview tattooing.

---

## Phase 4 — Session Completion and Status Normalization

### Goal
Make run-state and completion-state transitions deterministic.

### Why this phase is required
A system that finishes work but still looks busy trains operators to distrust the UI. That kind of mismatch slows debugging and encourages manual workarounds.

### Scope
- Normalize `mark_idle()` / loaded-session status restoration behavior.
- Verify completion-state behavior with and without a loaded session.

### DoD
- No stale `Requesting ...` state after a finished run.
- Loaded-session and no-session completion states are deterministic.

---

## Phase 5 — Regression Net

### Goal
Prevent repaired seams from reopening silently.

### Why this phase is required
A bug is not really fixed until a future change can fail a test when it tries to reintroduce the bug.

### Scope
Add targeted regression tests for:
- context continuity
- result-contract safety
- stream render idempotence
- event ordering and single commit behavior

### DoD
- Each repaired bug class has at least one targeted regression test.
- The tests fail when stale patterns return.

---

## Phase 6 — Architecture Simplification

### Goal
Reduce fragility by collapsing overlapping runtime spines where safe.

### Why this phase is required
Hotfixes are more expensive in a system with multiple partially-overlapping ways to do the same thing.

### Scope
- Identify the canonical send spine.
- Reduce or retire legacy overlapping pathways after stabilization.

### DoD
- One canonical send path is authoritative.
- Legacy pathways are either removed or explicitly gated.

---

## Phase 7 — Governance Hardening and Promotion

### Goal
Make the repaired baseline easier to maintain than the broken one.

### Why this phase is required
Technical fixes without process reinforcement usually decay.

### Scope
- Baseline promotion rules
- branch discipline reinforcement
- explicit sprint completion evidence
- post-build audit discipline

### DoD
- Recovery progress is visible in `RECOVERY_LEDGER.md`.
- Each accepted sprint has evidence, owner, and status.
- The post-recovery baseline is auditable.

---

## Rules for Volunteers

1. **Do not widen scope silently.**
2. **Do not mix continuity, render, and governance work into one patch unless explicitly authorized.**
3. **Treat the ledger as the source of truth for what is actually done.**
4. **When in doubt, fix the earliest causal layer first.**
5. **If a claim is not tested yet, say so.**
6. **Prefer a small passing packet over a large clever packet.**

---

## Expected Deliverables Per Phase

Each phase should produce:

- a scoped orchestration packet
- the changed files list
- test evidence
- acceptance result
- a ledger update
- a post-build audit note

---

## Completion Rule

This recovery program is complete only when:

- all phases are either `COMPLETE` or explicitly `WAIVED` by operator decision,
- the final baseline is promoted from a clean branch lineage,
- and the ledger shows enough evidence that a new volunteer can understand what changed and why.
