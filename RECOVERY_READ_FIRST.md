# ATTICUS Recovery Read-First Guide

Updated: 2026-04-10
Baseline: release-candidate
Status: staged stabilization work in final phases — most seam repairs
landed; governance hardening and Phase 6 architecture simplification
pending operator audit

---

## Purpose

This file is a read-first pointer for volunteers and reviewers joining the repository during the staged recovery program.

It exists because the repository is currently in a stabilization phase where normal feature planning is not enough by itself. Recovery work must follow a stricter order than ordinary roadmap work.

---

## Read These Files First

1. `RECOVERY_PROGRAM.md`
   - Read this first for the phase sequence, rationale, and definitions of done.
2. `RECOVERY_LEDGER.md`
   - Read this second for current status, evidence, owners, packet ids, and completion tracking.
3. `DEV_LIFECYCLE.md`
   - Read this third for engineering rules, gates, protected surfaces, and delivery standards.
4. `ORCHESTRATION.md`
   - Read this fourth for packet format, reviewer order, and build authority.
5. `ROADMAP.md`
   - Read this fifth for broader planned work outside the immediate recovery sequence.

---

## Why This Addendum Exists

During a normal sprint cycle, a volunteer could usually open `DEV_LIFECYCLE.md`, then `ORCHESTRATION.md`, then `ROADMAP.md` and start reasoning about the next packet.

That is not enough during recovery mode.

Right now, the repository has active work items that are tightly coupled to bug causality and branch hygiene:

- context continuity
- transcript render duplication
- mission-result contract hardening
- baseline promotion discipline

If a volunteer starts from the general roadmap without seeing the recovery program first, they can accidentally treat a recovery-phase repair like ordinary feature work.

This addendum exists to stop that mistake.

---

## Volunteer Rule of Thumb

If the repo is in staged stabilization mode:

- read recovery docs first
- read lifecycle/governance second
- read roadmap after that

In simple terms:

- recovery docs tell you **what order to repair things in**
- lifecycle and orchestration docs tell you **how to do the work safely**
- roadmap tells you **what else exists beyond the immediate repair queue**

---

## Completion Preference Note

Optional governance and documentation upgrades should be staged when they materially improve clarity, onboarding, or baseline traceability **and** do not widen runtime scope.

This is one of those upgrades.

It does not change runtime behavior.
It does reduce onboarding ambiguity.
It does improve completeness.

---

## Pending Follow-On

When a direct file-update-capable pass is available, this read-first order should also be reflected in the onboarding references inside `ROADMAP.md` and, if desired, the `DEV_LIFECYCLE.md` read-first list.

Until then, this file serves as the repo-native recovery onboarding pointer.
