# ATTICUS Roadmap

Updated: 2026-12-19
Reconstruction build: v5.1.0b5

---

## How This File Works

This file tracks planned future work, the current pipeline phase, deferred architectural tracks, and process discipline rules. It is the connective tissue between `DEV_LIFECYCLE.md` (how to build) and `WORK_LOG.md` (what was built).

AI models joining mid-stream: read this file to understand where the project is and what constraints apply before proposing or executing work.

---

## Critical priority — local-first operation

Reliable operation with authoritative local project state is the first practical milestone. An operator should be able to reopen and continue a project independently of any one provider. External processing should be optional and limited to material the operator authorizes. A model listing or a provider name alone cannot establish that execution stays on the device.

1. Independently replay R5 revision 7 on PR #112. Check Worker launch and closed-store accounting, Stop and Close on both desktops, failed usage recovery, persistent Auto discrepancies and immediate continuation. Retain M1–M8 and all earlier gates. Track MPO-TEST-20261217-001 and physical Windows acceptance separately. Keep one native execution slot and require separate Operator authorization to lift the merge hold.
2. Qualify ordinary Send and Step persistence under a separate MPO-DEV-206 packet. A failed save must be visible, and recovery must reconcile locally without repeating the request.
3. Require evidence of local operation, endpoint choice, restart behavior and disclosure boundaries before claiming local-first readiness. Further runtime development and desktop cutover require separate approval.

## PySide6 migration

Native reconstruction proceeds in versioned increments on `release-candidate`. PR #107 at v5.0.1 delivered Bridge Step. ORCH-20261203-004 / MPO-DEV-203 establishes the v5.1.0b1 shell, shared actions and persistent settings foundation. Both desktops use the existing provider, worker and SQLite contracts. Tk remains the default desktop during operator testing.

| Next milestone | Acceptance check |
|---|---|
| Python development environment (MPO-DEV-208) | Track native Windows RSS, full regression and clean-wheel results in CI. Record the operator's repeat setup, both launchers and retained-profile retest separately. |
| Bridge Step (MPO-DEV-201) | Native Step uses the configured starter and rotates through eligible participants. Operator acceptance covers initial send, continuation after reload, cancellation and spend rejection. |
| Versioned native shell (first increment of MPO-DEV-203) | Compare CLI, About and installed build metadata. Verify action availability, Apply, Save, Cancel, failure feedback and restart with an existing session. |
| Native Bridge Auto (MPO-DEV-201) | Build 5.1.0b2 adds bounded rotation with typed provider history and durable completion. Operator retest covers configured starter/order, Stop, partial output and reload. |
| Native interactive workers (MPO-DEV-202) | Build 5.1.0b3 adds bounded operator-launched workers. Verify pause, instruction, finish, explicit handoff, privacy after reload, retry, discard and close on Windows. PR #111 merged R4 (5.1.0b4) with technical acceptance withheld. PR #112 remains on hold for independent review of R5 revision 7 (5.1.0b5), earlier acceptance cases and eligible GitHub approval. Keep MPO-DEV-206 separate and next. |
| Persistence integrity (MPO-DEV-206, separate next packet) | The ordinary Send and Step failure was reproduced. Verify visible failure, consistent state, restart and idempotent recovery without another provider request. See the [R4 assessment](ARCHITECTURE.md#r4-architecture-assessment). |
| Remaining controls | Settings and profiles, prompt packs, cost dashboard, JSONL, diagnostics, attachments and TTS. |
| Desktop cutover | Run the source and installed launchers on Windows, verify existing profiles and sessions, and run operator-approved live provider checks before changing the default. |

## Current Pipeline Phase

The critical path is Worker integrity followed by ordinary response persistence and reliable local operation. Earlier recovery milestones below describe historical work. Physical Windows verification and approved live-provider checks remain separate acceptance gates.

Subsequent program-changing increments advance the application build under [VERSIONING.md](VERSIONING.md).

---

## Completed Stages

| Stage | Version | Scope | Status |
|-------|---------|-------|--------|
| 0 | alpha.1 | Tech Debt & Global Observability | ✅ Complete |
| 1 | alpha.2 | UI & Config Restructure | ✅ Complete |
| 2 | alpha.3 | Archives & DB Hierarchy | ✅ Complete |
| 3 | alpha.4 / .4.1 | Worker Factory + Hygiene | ✅ Complete |
| 4 | beta.1 | Dynamic Control Signals & Distillation | ✅ Complete |
| 4.1 | beta.1.1 | P0 Triage & Runtime Trust | ✅ Complete |
| 4.2 | beta.1.2 (b2) | Sampling Safety Envelope | ✅ Complete |
| 4.3 | beta.1.3 (b3) | Sampling Envelope Wiring | ✅ Complete |
| 4.4 | beta.1.4 (b4) | Launch Provenance Guard | ✅ Complete |
| 5 | beta.2 (b5) | Observability Spine | ✅ Complete |
| 5.1 | TDC-1 | Tech Debt Cancellation (3 phases) | ✅ Complete (92%) |
| 5.2 | b5→b6 | Ollama/Gemma Integration (Sprints B1–B3.1) | ✅ Complete |
| 6 | b6 | Recovery Program (Phases 0–7) | Recovery Program (Phases 0–7) ✅ COMPLETE |

---

## Post-Recovery Implementation Program

Governed by master packet ORCH-20260411-010 (merged PR #92).

| Packet | Phase | Title | Status |
|--------|-------|-------|--------|
| ORCH-20260411-011 | 1 | State Normalization | ✅ COMPLETE — PR #93 |
| ORCH-20260411-012 | 2 | Runtime Authority Map + Session Startup Unification | ✅ COMPLETE — landed 96e6359 |
| ORCH-20260411-013 | 3 | UI Wiring Audit + Operator-Truth Fixes | IN_PROGRESS |
| ORCH-20260411-014 | 4 | Settings UI Consolidation / Facelift | QUEUED |
| ORCH-20260411-015 | 5 | Verification Hardening + Release-Gate Improvement | QUEUED |
| ORCH-20260411-016 | 6 | Meta-Cognition Prerequisite Architecture | QUEUED |

---

## Recovery Program Status

The Recovery Program was a staged stabilization effort addressing five overlapping failure classes. Full historical detail in `WORK_LOG.md`.

| Phase | Title | Status |
|-------|-------|--------|
| 0 | Rebaseline and Branch Hygiene | ✅ COMPLETE |
| 1a | Context Continuity Hotfix (manual-send) | ✅ COMPLETE — PR #78 |
| 1b | Context Continuity Hotfix (bridge_auto) | ✅ COMPLETE — PR #82 |
| 2 | Result Contract Hardening | ✅ COMPLETE — PR #83 |
| 3 | Live Transcript Render Repair | ✅ COMPLETE (verified-only) |
| 4 | Session Completion and Status Normalization | ✅ COMPLETE — PR #84 |
| 5 | Regression Net | ✅ COMPLETE — PR #85 |
| 6 | Architecture Simplification | ✅ COMPLETE — PR #86 |
| 7 | Governance Hardening and Promotion | ✅ COMPLETE — PR #87 |

---

## Planned — Immediate (Current Sprint Window)

### I3 — Sprint A (Stop Button Grid Collision Fix + Headless Test Skip Guards)
- **Priority:** P1
- **Scope:** Approved but unbuilt. Stop button layout collision in UI grid. Headless test skip guards for CI.
- **Status:** APPROVED_FOR_BUILD

---

## Planned — Near-Term (Pre-RC)

### N1 — Live-Provider Integration Verification
- **Priority:** P0 (blocks RC)
- **Depends on:** Sprint A
- **Scope:** Execute the full verification checklist with real API keys in a GUI environment. Verify: sampling resolver end-to-end, corruption hardening, transcript integrity, distillation cost attribution, multi-agent spawn loop.
- **Deliverable:** Verification report with evidence snapshots.

### N2 — Sprint B (Settings Consolidation / DoD Overlay Removal)
- **Priority:** P1
- **Scope:** Settings UI cleanup — consolidate panels, remove DoD overlay, group fields logically.
- **Status:** PLANNED
- **Governed by:** ORCH-20260411-014

### N3 — Sprint C (Streaming Investigation)
- **Priority:** P1
- **Scope:** Investigate and resolve remaining streaming behavior inconsistencies.
- **Status:** PLANNED

### N4 — Session Startup Unification
- **Priority:** P1
- **Scope:** Consolidate manual-send and bridge_auto session startup into a single authoritative path. Identified by deep research review as high-severity structural issue.
- **Status:** COMPLETE — duplicate adapter construction and session-launch logic unified via `_build_adapter()` and `_launch_headless_session()`. 6 regression tests added.
- **Governed by:** ORCH-20260411-012

### N5 — UI Wiring Audit
- **Priority:** P1
- **Scope:** Enumerate every UI control, trace event handlers, confirm correct backend binding. Disable or remove orphan controls. Add integration tests.
- **Status:** COMPLETE — 55+ controls inventoried, dead LoopEngine handler spine removed (7 methods, ~75 lines), Stop button wiring corrected, 13 operator-truth regression tests added.
- **Governed by:** ORCH-20260411-013

### N6 — Legacy effective_temperature/effective_top_p Removal
- **Priority:** P1
- **Depends on:** N1 verification confirming resolver exclusivity
- **Scope:** Delete deprecated sampling helpers after confirming zero callers.

### N7 — Pre-Existing Test Failures
- **Priority:** P1
- **Status:** The Qt branch restored the complete pytest, Ruff and mypy gates. The historical WAV failure did not reproduce in this run. See the December 3 work log.

---

## Planned — Mid-Term (RC → v5.0.0 Release)

### M1 — Settings UI Redesign
- **Priority:** P2
- **Scope:** Reorganize into tabs/sections (Providers, Voice/TTS, Advanced). Consistent labeling, advanced toggle, visual polish. Identified by deep research review as medium-severity UX issue.

### M2 — WorkerRegistry & StoredMemoryCell UI
- **Priority:** P2
- **Scope:** Read-only UI surface for browsing active workers and stored memory cells.

### M3 — Error Recovery & Retry Logic
- **Priority:** P2
- **Scope:** Retry logic for transient provider failures in multi-agent loop.

### M4 — UI Integration Testing
- **Priority:** P2
- **Scope:** Automated end-to-end test coverage for major UI flows. Verify Tkinter combobox behavior.

### M5 — Release Candidate and v5.0.0 Tag
- **Priority:** P0
- **Entry criteria:** N1 verification complete, all P0/P1 items closed
- **Scope:** Final regression pass, tag, package.

---

## Planned — Long-Term (Post-v5.0.0)

### L1 — DEBT-03: CodeRunner Sandboxing
- **Scope:** Sandbox the CodeRunner execution environment. Currently off by default.

### L2 — DEBT-06: Compression Pipeline
- **Scope:** Transcript compression for long-running sessions.

### L3 — DEBT-02 Residual: SDK Exception Narrowing
- **Scope:** Narrow remaining ~52 broad catches at SDK boundaries to specific exception types.

### L4 — Schema v9+ Planning
- **Scope:** Design next schema migration when persistent features require it.

### L5 — Package Distribution
- **Scope:** pyproject.toml hardening, wheel/sdist, optional installer for non-developer operators.

### L6 — Multi-Child Coordination
- **Scope:** Parent turns spawn multiple child workers; coordinate parallel children and merge results.

---

## Deferred Architectural Tracks

These are explicitly deferred, NOT canceled. They preserve the long-term vision without burdening the current sprint cycle.

### Meta-Cognition / Symbol-Driven Control
- **Status:** Deferred — design phase only
- **Vision:** The LLM emits predefined control tokens during streaming; the program intercepts them to change logic flow dynamically.
- **Current state:** Wholly unimplemented. No parser, no token grammar, no control interpreter.
- **Deep research assessment:** Readiness 3/10. Premature implementation risks brittle token-based interfaces.
- **Prerequisites before implementation:** (a) precise token definition document; (b) standalone `SymbolLexer` + `ControlInterpreter` with tests; (c) infrastructure stub in chat loop that captures tokens (log-only); (d) safety sandbox with run limits and undo capability.
- **Architecture direction:** Out-of-band control loop with Cartesian split between LLM output and execution engine. Event-driven, not inline string parsing.
- **Target phase:** Post-v5.0.0 dedicated sprint after core is stable.

### Diagnostic / Catalog Database
- **Status:** Deferred
- **Vision:** Separate SQLite database storing stable component catalog metadata.
- **Foundation:** `core/component_identity.py` provides in-memory registry (can be persisted later).
- **Target phase:** v5.1.0 or dedicated diagnostic sprint.

### Object Self-Awareness Architecture
- **Status:** Deferred (first stage delivered in beta.2)
- **Vision:** ATTICUS components describe themselves, their state, and their relationships.
- **Foundation:** ComponentInfo registry, IntrospectionService, debug snapshot surface.
- **Next steps:** Richer metadata, cross-component mapping, persistent identity.
- **Target phase:** v5.1.0+

### Dynamic Orchestration Runtime Extensions
- **Status:** Deferred
- **Vision:** Local-first inference, routing + consensus execution, temporal memory cells, selective packet compilation, telemetry-driven bounded optimization.
- **Source:** `MPO_META_COGNITION_ARCH_EXTENSION.md` (archived)
- **Target phase:** Post-v5.0.0

---

## Anti-Tech-Debt Discipline Rules

1. **No silent scope expansion.** Every sprint has locked scope. Work outside scope requires a new sprint proposal.
2. **No "I'll clean it up later" without a ticket.** Debt must be logged in `KNOWN_ISSUES.md` with a DEBT tag and tracked here.
3. **Protected surfaces are load-bearing.** The list in `DEV_LIFECYCLE.md` is structural. Modification requires explicit sprint scope authorization.
4. **Epistemic honesty over completeness.** "Under active verification" is always better than a false claim.
5. **No hot-path runtime burdens without measurement.** New observability features must be on-demand or amortized. Continuous polling and per-event DB writes require performance justification.

---

## Database upgrade reliability

PR #102 covers rollback and retry on interrupted upgrades and serializes concurrent migration writers. It preserves the schema-9 format. Recovery tooling for databases already left in a partially upgraded state remains open.

## Instrumentation Rollout Policy

| Stage | Scope | Overhead | Example |
|-------|-------|----------|---------|
| **1. On-demand** | Snapshot when operator requests | Zero when idle | Debug Snapshot dialog, verification hooks |
| **2. Per-turn** | Data at natural execution boundaries | Amortized | Sampling telemetry, finish_reason capture |
| **3. Continuous** | Background polling or event-driven | Must be bounded | Future: component health monitor (NOT implemented) |

Current baseline operates at Stages 1 and 2 only.

---

## How to Add New Work

1. Identify the correct priority tier (P0=blocks release, P1=should-fix-before-release, P2=post-release).
2. State dependencies explicitly.
3. Keep scope descriptions to 2–4 sentences.
4. New items go into the appropriate tier section above.
5. When a sprint executes an item, move it to the **Completed Stages** table with a version number and ✅.
6. Log the completed work in `WORK_LOG.md`.
