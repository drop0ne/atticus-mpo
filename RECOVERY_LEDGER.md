# ATTICUS Recovery Ledger

Updated: 2026-04-09
Baseline: release-candidate
Tracking Branch: orchestration/2026-04-09-recovery-program-ledger
Purpose: completion tracking for the staged repo recovery program

---

## How to Use This Ledger

This file is the completion ledger for `RECOVERY_PROGRAM.md`.

It exists for one reason: volunteers, reviewers, and the operator need a single place to answer these questions quickly:

- What phase are we in?
- What is actually complete?
- What is only planned?
- What evidence proves completion?
- What branch, packet, PR, or commit delivered the work?
- What is blocked, and by what?

If a fix is not recorded here, it should be treated as **not yet accepted as baseline truth**.

---

## Status Vocabulary

- `PLANNED` — defined but not started
- `IN_REVIEW` — under review before build
- `APPROVED_FOR_BUILD` — operator-approved and ready for the writer
- `IN_PROGRESS` — active build work underway
- `BUILT_PENDING_AUDIT` — built but not yet post-build audited
- `COMPLETE` — accepted into baseline
- `BLOCKED` — cannot proceed without dependency or decision
- `WAIVED` — intentionally skipped by operator decision

---

## Phase Tracker

| Phase | Title | Status | Priority | Owner | Packet ID | Branch | PR | Commit / SHA | Evidence | Notes |
|------|-------|--------|----------|-------|-----------|--------|----|--------------|----------|-------|
| 0 | Rebaseline and Branch Hygiene | PLANNED | P0 | ATTICUS-CTRL-NODE / Operator | TBD | TBD | TBD | TBD | baseline verification | Confirm clean origin and freeze contaminated branches |
| 1 | Context Continuity Hotfix | PLANNED | P0 | ATTICUS-CTRL-NODE → ATTICUS-BUILD-NODE | ORCH-20260409-001 | bugfix/2026-04-09-context-continuity-hotfix | TBD | TBD | provider-context test + audit | Current highest-value repair |
| 2 | Result Contract Hardening | PLANNED | P0 | ATTICUS-CTRL-NODE → ATTICUS-BUILD-NODE | TBD | TBD | TBD | TBD | crash regression test | Eliminate mission/turn result mismatch risk |
| 3 | Live Transcript Render Repair | PLANNED | P1 | ATTICUS-CTRL-NODE → ATTICUS-BUILD-NODE | TBD | TBD | TBD | TBD | stream render repro + fix evidence | Keep separate from persistence and continuity |
| 4 | Session Completion and Status Normalization | PLANNED | P1 | ATTICUS-CTRL-NODE → ATTICUS-BUILD-NODE | TBD | TBD | TBD | TBD | completion-state test | Fix stale run-state trust issues |
| 5 | Regression Net | PLANNED | P1 | ATTICUS-CTRL-NODE → ATTICUS-BUILD-NODE | TBD | TBD | TBD | TBD | test suite delta | Convert repaired seams into guardrails |
| 6 | Architecture Simplification | PLANNED | P2 | ATTICUS-CTRL-NODE → ATTICUS-BUILD-NODE | TBD | TBD | TBD | TBD | design + code review | Reduce overlapping runtime spines |
| 7 | Governance Hardening and Promotion | PLANNED | P2 | ATTICUS-CTRL-NODE / Operator | TBD | TBD | TBD | TBD | promotion checklist | Lock in the repaired baseline |

---

## Per-Phase Completion Checklist

Copy this block under the relevant phase when work begins.

```md
### Phase X — <title>
- Status:
- Packet ID:
- Target Branch:
- Reviewer Passes:
  - ChatGPT:
  - Gemini:
  - Claude Review:
  - Operator:
- Builder:
- Start Date:
- End Date:
- Changed Files:
  - 
- Tests Run:
  - `pytest`
  - `ruff check .`
  - `mypy .`
- Acceptance Criteria:
  - 
- Evidence:
  - commit:
  - pr:
  - audit note:
- Regressions Observed:
  - 
- Notes:
  - 
```

---

## Active Risks

| Risk ID | Description | Phase Exposure | Severity | Mitigation | Status |
|--------|-------------|----------------|----------|------------|--------|
| R-01 | Branch contamination reintroduces stale `ui/app.py` behavior | 0-7 | High | branch from `release-candidate` only | OPEN |
| R-02 | Context continuity fix accidentally re-commits old turns | 1 | High | read-only seeding + regression test | OPEN |
| R-03 | Render bug gets mixed into continuity patch and blurs causality | 1, 3 | High | keep packets separate | OPEN |
| R-04 | Mission-result hardening misses a fallback path | 2 | Medium | explicit terminal-state audit | OPEN |
| R-05 | Volunteers mark work as done without post-build audit | 0-7 | Medium | require evidence fields before COMPLETE | OPEN |

---

## Baseline Promotion History

| Date | From Branch | To Baseline | Reason | Evidence |
|------|-------------|-------------|--------|----------|
| 2026-04-09 | release-candidate | active clean baseline | post-PR-75 baseline referenced by recovery program | compare + repo verification |

---

## Rules for Updating This Ledger

1. Do not mark a phase `COMPLETE` until post-build audit is logged.
2. Do not replace evidence with narrative summaries.
3. If a phase is partially done, update the status and notes instead of pretending completion.
4. If the operator changes scope, record the change in notes.
5. If a PR is abandoned or superseded, preserve the record instead of deleting it.

---

## Minimum Evidence to Mark COMPLETE

A phase may be marked `COMPLETE` only if all of the following exist:

- approved packet id
- target branch
- changed files list
- tests run
- commit or PR reference
- post-build audit note
- acceptance criteria result

If one of these is missing, the phase should remain `BUILT_PENDING_AUDIT`, `IN_PROGRESS`, or `BLOCKED`.
