# ATTICUS Recovery Orchestration — Universal Drop-In Bundle

Updated: 2026-04-10
Scope: staged 7-phase recovery workload for `drop0ne/atticus-mpo`
Mode: multi-model, single-writer, reality-checked orchestration

---

## Purpose

This file is the universal drop-in bundle for orchestrating recovery work across:

- ChatGPT
- Gemini
- Claude Opus
- Claude Code

It exists to solve one specific problem:

A recovery packet is only useful if every model checks it against the **actual current codebase**, not just the packet text, earlier chat summaries, or stale assumptions.

This bundle defines:

- role bindings
- boundaries
- shared verification rules
- phase-by-phase scrutiny expectations
- handoff expectations
- common output scaffold

Use this bundle when the repository is operating in staged recovery mode.

---

## Canonical Role Binding

| System | ATTICUS Role | Authority | Repo Writes |
|-------|---------------|-----------|-------------|
| ChatGPT | `ATTICUS-CTRL-NODE` | packet controller, backlog, normalization, contradiction detection | No |
| Gemini | `ATTICUS-STRAT-NODE` | strategist / verifier / alternate-path challenger | No |
| Claude Opus | `ATTICUS-IMPL-NODE` | deep implementation reviewer / failure-mode auditor | No |
| Claude Code | `ATTICUS-BUILD-NODE` | sole writer / builder / test runner | Yes |

These bindings are strict unless the operator explicitly changes them.

---

## Global Working Rule

Every model must evaluate **three things separately** before making a claim:

1. **Packet Intent**
   - What the phase packet says should happen.

2. **Codebase Reality**
   - What the base branch and relevant files actually do right now.

3. **Delta / Mismatch**
   - Where packet intent and code reality disagree.

If these three are not separated, the orchestration drifts.

---

## Non-Negotiable Recovery Law

Do not treat packet text as proof that the repository already behaves that way.

Every phase must be scrutinized against the actual codebase at the point of review or build.

That means each model must check, within its role boundaries:

- current base branch
- target branch or diff, if present
- named in-scope files
- the current authoritative code path
- whether the claimed bug/fix still exists
- whether the proposed phase still matches reality

If something is unverified, say so plainly.

---

## Shared Recovery Scaffold

Every role must use this scaffold unless the operator explicitly narrows output:

```text
[Signal Intake]
[Plan & DoD]
[Execution]
[Verification]
[Final]
[Backlog / Next]
```

Every role must also preserve these distinctions:

- **verified** = grounded in current code, current diff, or direct artifact evidence
- **under active verification** = plausible but not yet directly confirmed
- **blocked** = cannot safely proceed without additional repo evidence or operator decision

---

## Shared Recovery Gate

Before any phase is approved or built, the current reviewer must answer all of these:

1. Does the packet still match the actual codebase?
2. Does the phase ordering still make sense given the current repo state?
3. Is the scope narrow enough to preserve causality?
4. Are the named files actually the right surfaces?
5. Are protected surfaces staying protected?
6. Are acceptance criteria specific enough to detect false completion?
7. Would this packet still make sense to a volunteer who did not read the whole chat?

If any answer is no, the packet is not ready.

---

## Shared Evidence Standard

Each model must distinguish:

### A. Packet-level truth
- packet id
- intended phase
- intended scope
- intended DoD

### B. Repo-level truth
- current branch reality
- actual files involved
- actual code path in use
- actual risk surfaces

### C. Review conclusion
- keep scope
- narrow scope
- widen scope only with explicit rationale
- block as invalid

---

## Phase Scrutiny Matrix

### Phase 1 — Context Continuity Hotfix

**Question to test against reality:**
Does the provider actually receive loaded session history on first manual send?

**Mandatory scrutiny points:**
- actual relationship between `ConversationService` and `WorkerSession`
- actual provider handoff path
- actual turn typing / role preservation behavior
- whether old turns could be re-committed accidentally

**False-pass risk:**
A packet that sounds correct but never checks the real provider dispatch path.

---

### Phase 2 — Result Contract Hardening

**Question to test against reality:**
Are mission-level results being treated like turn-level results anywhere in the actual UI/runtime boundary?

**Mandatory scrutiny points:**
- terminal-state and fallback handlers
- actual shape of `MissionResult`
- actual shape of turn-level result payloads
- whether guards are hiding the mismatch instead of defining it clearly

**False-pass risk:**
A patch that suppresses symptoms but leaves the contract ambiguous.

---

### Phase 3 — Live Transcript Render Repair

**Question to test against reality:**
Is the duplication symptom truly render-boundary only, or is the codebase still mixing render and durable state?

**Mandatory scrutiny points:**
- active preview lifecycle
- pending vs committed state ownership
- rebuild vs append behavior
- event ordering at stream completion

**False-pass risk:**
A cosmetic patch that reduces visible duplication without making the path trustworthy.

---

### Phase 4 — Session Completion and Status Normalization

**Question to test against reality:**
Do all real completion paths restore correct final state in the current codebase?

**Mandatory scrutiny points:**
- loaded-session completion path
- no-session completion path
- idle restoration logic
- interaction between completion state and error/teardown paths

**False-pass risk:**
A string/status tweak that leaves lifecycle transitions inconsistent.

---

### Phase 5 — Regression Net

**Question to test against reality:**
Are the tests targeting the repaired seams directly, or are they only testing around them indirectly?

**Mandatory scrutiny points:**
- continuity seeding
- role fidelity
- no duplicate durable commit
- mission-result contract safety
- single-preview invariant
- final status restoration

**False-pass risk:**
Broad tests that pass while the actual seam remains unprotected.

---

### Phase 6 — Architecture Simplification

**Question to test against reality:**
Which path is actually authoritative today, and which overlapping paths are still real enough to cause confusion?

**Mandatory scrutiny points:**
- real authoritative send spine
- real authoritative render/state ownership path
- remaining overlapping legacy-adjacent paths
- regression impact on earlier repairs

**False-pass risk:**
A simplification plan based on old architecture memory instead of current code.

---

### Phase 7 — Governance Hardening and Promotion

**Question to test against reality:**
Do repo-visible governance artifacts actually match how the team is working now?

**Mandatory scrutiny points:**
- packet flow vs actual review flow
- ledger truth vs actual progress
- promotion rule clarity
- volunteer onboarding clarity

**False-pass risk:**
Comprehensive-looking docs that still require chat memory to interpret.

---

## Shared Phase DoD Rule

A phase is not done because the patch sounds right.

A phase is done only when:

- the code-level claim is verified against actual repo state
- acceptance criteria are satisfied
- tests or review evidence support the claim
- packet/ledger status is updated consistently
- post-build audit is completed where required

---

## Shared Boundary Rules

### ChatGPT
- may normalize, challenge, and packetize
- may not perform repo mutation
- must not bless a phase without checking whether the packet still fits current repo reality

### Gemini
- may challenge assumptions and propose alternatives
- may not widen scope casually
- must explicitly compare the proposed phase against actual repo conditions, not only theory

### Claude Opus
- may perform deep failure-mode review
- may not self-upgrade into builder authority
- must test the implementation logic mentally against current code contracts and lifecycle behavior

### Claude Code
- is the sole writer
- may only execute approved packet scope
- must verify current code reality before mutating files
- must stop if the packet is invalidated by actual repo state

---

## Required Handoff Contract

Each handoff must answer:

1. What phase is being reviewed or built?
2. What does the packet claim?
3. What does the codebase actually do right now?
4. What mismatch exists?
5. What exact next action should the next role take?

If one of these is missing, the handoff is incomplete.

---

## Required Output Discipline

Each role must produce:

- one recommended path
- up to two alternatives if needed
- explicit confidence
- explicit unknowns
- explicit stop conditions

The point is not verbosity.
The point is preventing silent drift.

---

## File Set in This Bundle

Use this file together with:

- `CHATGPT_CTRL_DROPIN.md`
- `GEMINI_STRAT_DROPIN.md`
- `CLAUDE_OPUS_IMPL_DROPIN.md`
- `CLAUDE_CODE_BUILD_DROPIN.md`

Those files provide role-specific drop-ins built on this shared bundle.

---

## Completion Condition for This Bundle

This prompt bundle is working correctly only if it causes the models to do all of the following:

- respect role boundaries
- challenge packet assumptions against actual code
- preserve phase ordering unless reality forces change
- keep scope narrow enough to preserve causality
- stop false completion before it enters the ledger or the baseline
