# KNOWN_ISSUES.md — Atticus v5.0.0-alpha.4.1

Updated: 2026-03-31 by Claude Opus 4.6
Sprint: Canonicalization & Hygiene (alpha.4.1)

---

## Completed Through v5.0.0-alpha.4

### Stage 0 — v5.0.0-alpha.1: Tech Debt & Global Observability
- SCHEMA_VERSION constant fixed (2→7).
- Turn.cost_usd model/DB alignment — end-to-end persistence wired.
- DEBT-05 resolved — all AppConfig collection fields converted to tuples.
- DEBT-02 partial — `_commit_turn()` narrowed to `PersistenceError`.
- TraceContext (`core/trace_context.py`) — thread-local correlation context.
- AuditService (`services/audit_service.py`) — durable SQLite audit trail.
- Migration v7 — `audit_log` table with indexes.
- Broad logging coverage exists across critical paths; full module-level completeness remains under active verification (explicit loggers are still missing from core/types.py, core/session_executor.py, providers/base.py, etc.).

### Stage 1 — v5.0.0-alpha.2: UI & Config Restructure
- Objective relocated to main window (`Session Objective (System Protocol)`).
- `max_spend_usd` on AppConfig (config-only, no enforcement at this layer).
- `WorkerConfigOverride` frozen dataclass (data structure only).
- WorkerWindow `Send to Main Chat` state gating (CREATED/PAUSED_FOR_OPERATOR/COMPLETED + content).

### Stage 2 — v5.0.0-alpha.3: Archives & DB Hierarchy
- `SessionInfo.parent_session_id` — parent/child session hierarchy.
- `StoredMemoryCell` frozen dataclass — avoids collision with existing `MemoryCell`.
- Schema v8 migration — `parent_session_id` column + `stored_memory_cells` table.
- Memory cell CRUD via SqliteStore and ConversationService.

### Stage 3 — v5.0.0-alpha.4: The HR Department (Worker Factory)
- WorkerRegistry — thread-safe active worker tracking.
- Budget enforcement — `max_spend_usd` checked at TURN_COMPLETED seam in `_run_real()`. Pauses to `PAUSED_FOR_OPERATOR` with system transcript entry when exceeded.
- WorkerFactory — spawns headless child workers via `WorkerSession.start()` with override + budget.
- Headless compatibility confirmed — zero Tkinter imports in session/factory/registry.

---

## Still Open — DEBT

- **DEBT-02 residual:** ~15 broad catches at SDK boundaries. Intentional safety nets.
- **DEBT-03:** CodeRunner not sandboxed.
- **DEBT-06:** Compression pipeline unimplemented.

---

## Under Active Verification

- **`turns.cost_usd` runtime truthfulness**: persistence wired but not verified with live providers.
- **Observability completeness**: Broad logging coverage exists across critical paths; full module-level completeness remains under active verification (explicit loggers are still missing from core/types.py, core/session_executor.py, providers/base.py, etc.).
- **Budget enforcement live-provider verification**: enforcement logic tested with fake executors and deterministic cost estimators only; not yet verified with real provider API calls and real pricing.
- **Alpha.2 Part 4 tkinter-dependent tests**: 12 tests skipped in headless CI; portable equivalent passes.

---

## Packaging Notes (alpha.4.1)

Stale v4-era residue removed in this hygiene pass:
- `HANDOFF_PROMPT_v4_6_2.md` — superseded by v5 offload chain
- `HANDOFF_STATE.yaml` — superseded by v5 SESSION_OFFLOAD docs
- `KNOWN_ISSUES.md` (v4.7.4) — superseded by this document

---

## Gate Summary (v5.0.0-alpha.4 — unchanged by hygiene pass)

| Gate | Status |
|------|--------|
| **pytest** | **PASS** — 724 passed, 67 skipped |
| **ruff** | **PASS** — 0 errors |
| **mypy** | **PASS** — 0 errors, 57 source files |
