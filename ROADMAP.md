# ATTICUS Roadmap — Planned Future Work

Updated: 2026-04-01
Baseline: v5.0.0b4

---

## How This File Works

This file tracks planned future work for ATTICUS. New items are added by slicing them into the workflow logically: each item belongs to an explicit stage, has a priority, a brief scope description, and a dependency chain. Items move from **Planned** → **In Progress** → **Complete** as sprints execute.

AI models building on this package should consult `DEV_LIFECYCLE.md` for the engineering process, and this file for what comes next.

---

## Current Status

The v5.0.0 multi-agent pivot is architecturally complete through beta.1.4:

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

---

## Planned — Near-Term (pre-RC)

### P1 — Live-Provider Integration Verification
- **Priority:** P0 (blocks RC)
- **Depends on:** beta.1.4
- **Scope:** Execute the full verification checklist (`services/verification_hooks.py::get_live_verification_checklist()`) with real API keys in a GUI environment. Verify: sampling resolver end-to-end, corruption hardening, transcript integrity, distillation cost attribution, multi-agent spawn loop.
- **Deliverable:** Verification report with evidence snapshots.

### P2 — Legacy effective_temperature/effective_top_p Removal
- **Priority:** P1
- **Depends on:** P1 verification confirming resolver exclusivity with live providers
- **Scope:** Refactor all three provider `_sampling_kwargs()` methods (OpenAI, Anthropic, Gemini) to read resolved numerics directly rather than calling the deprecated `effective_temperature()`/`effective_top_p()` helpers. Delete the deprecated methods after confirming zero callers.
- **Estimate:** Small (one sprint, ~3 provider files changed).

### P3 — UI Integration Testing
- **Priority:** P1
- **Depends on:** beta.1.4
- **Scope:** Verify Tkinter combobox behavior in a live GUI environment. Confirm: HOT_SAFE → DEFAULT_OFF constraint, Apply/Done persistence, symbolic var roundtrip, settings dialog rendering.
- **Deliverable:** UI test report.

---

## Planned — Mid-Term (RC → v5.0.0 release)

### P4 — WorkerRegistry & StoredMemoryCell UI
- **Priority:** P2
- **Depends on:** P1 verification complete
- **Scope:** Add a UI surface for browsing active workers (WorkerRegistry) and viewing stored memory cells (StoredMemoryCell) linked to sessions. Read-only initially.

### P5 — Error Recovery & Retry Logic
- **Priority:** P2
- **Depends on:** P1 verification complete
- **Scope:** Add retry logic for transient provider failures in the multi-agent loop. Coordinator should retry failed child workers before reporting failure to parent.

### P6 — Multi-Child Coordination
- **Priority:** P2
- **Depends on:** P4
- **Scope:** Allow a parent turn to spawn multiple child workers (currently limited to one per signal). Coordinate parallel children and merge distilled results.

### P7 — DEBT-03: CodeRunner Sandboxing
- **Priority:** P2
- **Scope:** Sandbox the CodeRunner execution environment to prevent untrusted code execution. Currently off by default; this work makes it safe to enable.

---

## Planned — Long-Term (post-v5.0.0)

### P8 — DEBT-06: Compression Pipeline
- **Scope:** Implement transcript compression for long-running sessions to manage context window and storage.

### P9 — DEBT-02 Residual: SDK Exception Narrowing
- **Scope:** Narrow the remaining ~15 broad catches at SDK boundaries to specific exception types.

### P10 — Schema v9+ Planning
- **Scope:** Design and implement the next schema migration when persistent features require it (e.g., turn-level finish_reason storage, worker lifecycle metadata).

### P11 — Package Distribution
- **Scope:** pyproject.toml entry-point hardening, wheel/sdist distribution, optional installer for non-developer operators.

---

## How to Add New Work

1. Identify the correct priority tier (P0=blocks release, P1=should-fix-before-release, P2=post-release).
2. State dependencies explicitly.
3. Keep scope descriptions to 2–4 sentences.
4. New items go into the appropriate tier section above.
5. When a sprint executes an item, move it to the **Current Status** table with a version number and ✅.
