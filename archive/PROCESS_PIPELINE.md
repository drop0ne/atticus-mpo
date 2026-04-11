# ATTICUS Process Pipeline

Updated: 2026-04-01
Baseline: v5.0.0b5

---

## Purpose

This file captures the active phase, planned phases, deferred architectural tracks, and anti-tech-debt discipline rules for the ATTICUS development process. It is the connective tissue between `ROADMAP.md` (what to build) and `DEV_LIFECYCLE.md` (how to build it).

**For AI models:** If you are joining this project mid-stream, read this file to understand where we are in the pipeline and what constraints apply before proposing or executing work.

---

## Current Active Phase

**Phase: Beta Hardening (v5.0.0-beta series)**

The multi-agent pivot architecture is complete. Current work focuses on:
- Runtime trust restoration (sampling safety, transcript integrity, provenance)
- Observability spine (introspection, component identity, debug surface)
- Preparing for live-provider integration verification (blocks RC)

The application is feature-complete for v5.0.0 scope. No new user-facing features are being added in the beta series.

---

## Next Planned Phases

### Phase: Live-Provider Verification (blocks RC)
- Execute the full verification checklist with real API keys in a GUI environment
- Verify: sampling resolver end-to-end, corruption hardening, transcript integrity, distillation cost attribution, multi-agent spawn loop
- Produce evidence snapshots via `services/verification_hooks.py`
- **Entry criteria:** beta.2 observability spine complete
- **Exit criteria:** verification report with evidence, all P0 items confirmed

### Phase: Release Candidate (v5.0.0-rc.1)
- Legacy `effective_temperature`/`effective_top_p` removal (provider refactor)
- UI integration testing (Tkinter combobox verification)
- Final regression pass
- **Entry criteria:** live-provider verification complete
- **Exit criteria:** all gates green, no P0 open items, operator sign-off

### Phase: v5.0.0 Release
- Tag and package final release
- Update README and documentation
- **Entry criteria:** RC sign-off

---

## Deferred Architectural Tracks

These are explicitly deferred, NOT canceled. They preserve the long-term vision without burdening the current sprint cycle.

### Diagnostic / Catalog Database
- **Status:** Deferred (approved for later implementation)
- **Vision:** Separate SQLite database storing stable component catalog metadata
- **Schema concept:** component_id, category, purpose, source_module, symbol_name, optional hash/snippet anchor, relationships
- **NOT:** High-frequency per-event telemetry, full code copies, per-widget-click writes
- **Foundation laid in beta.2:** `core/component_identity.py` provides the in-memory registry that can later be persisted
- **Target phase:** v5.1.0 or dedicated diagnostic sprint post-release

### Object Self-Awareness Architecture
- **Status:** Deferred (first stage delivered in beta.2)
- **Vision:** ATTICUS components can describe themselves, their state, and their relationships
- **Foundation laid in beta.2:** ComponentInfo registry, IntrospectionService, debug snapshot surface
- **Next steps:** Richer metadata, cross-component relationship mapping, persistent identity across sessions
- **Target phase:** v5.1.0+

---

## Anti-Tech-Debt Discipline Rules

1. **No silent scope expansion.** Every sprint has a locked scope. Work outside that scope requires a new sprint proposal through the three-model pipeline.

2. **No "I'll clean it up later" without a ticket.** If debt is created, it must be logged in KNOWN_ISSUES.md with a DEBT tag and tracked in ROADMAP.md.

3. **Protected surfaces are load-bearing.** The list in `DEV_LIFECYCLE.md` is not advisory — it is structural. Modifying a protected surface requires explicit sprint scope authorization.

4. **Epistemic honesty over completeness.** "Under active verification" is always better than a false claim of completion. Label uncertainty.

5. **No hot-path runtime burdens without measurement.** New observability, telemetry, or diagnostic features must be on-demand or amortized. Continuous polling, per-event DB writes, and per-widget-click instrumentation are not acceptable without explicit performance justification.

---

## Instrumentation Rollout Policy

Observability features are rolled out in stages:

| Stage | Scope | Overhead | Example |
|-------|-------|----------|---------|
| **1. On-demand** | Snapshot captured when operator requests | Zero when idle | Debug Snapshot dialog, verification hooks |
| **2. Per-turn** | Data captured at natural execution boundaries | Amortized over turn execution | Sampling telemetry at dispatch seam, finish_reason capture |
| **3. Continuous** | Background polling or event-driven | Must be bounded and configurable | Future: component health monitor (NOT implemented yet) |

Current beta series operates at Stages 1 and 2 only. Stage 3 requires explicit operator approval and performance measurement.

---

## How Future AI Nodes Should Handle Interruptions

The ATTICUS project experiences frequent context-switch interruptions (operator pivots, P0 triage, strategic redirects). AI nodes must:

1. **Read this file and ROADMAP.md before starting work.** Understand where the project is, not just what the immediate prompt says.

2. **Preserve long-term direction when executing short-term fixes.** A P0 triage sprint should not silently cancel deferred architectural tracks.

3. **Use the SESSION_OFFLOAD triad to maintain continuity.** Every sprint produces artifact + KNOWN_ISSUES + SESSION_OFFLOAD. The next node reads these to reconstruct context.

4. **Do not re-derive decisions that are already settled.** Check `DECISIONS.md` and `KNOWN_ISSUES.md` before proposing changes to established architecture.

5. **When in doubt, choose the narrowest safe interpretation.** Scope discipline is more valuable than cleverness.

---

## Alignment with Other Project Files

| File | Relationship |
|------|-------------|
| `ROADMAP.md` | **What** to build — prioritized backlog |
| `DEV_LIFECYCLE.md` | **How** to build — process rules for AI models |
| `PROCESS_PIPELINE.md` | **Where we are** — active phase, sequencing, deferred tracks |
| `KNOWN_ISSUES.md` | **What's broken** — current debt and verification gaps |
| `DECISIONS.md` | **Why** — historical decision log |
| `ARCHITECTURE.md` | **Structure** — module and layer overview |
