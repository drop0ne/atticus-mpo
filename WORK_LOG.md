# ATTICUS Work Log

**Consolidated record of all completed sprints, recovery phases, and significant changes.**

This file is append-only (new entries at top). It is the project's institutional memory. Every completed sprint, packet, or significant change must be recorded here. See `templates/WORK_LOG_ENTRY_TEMPLATE.md` for the entry format.

Updated: 2026-04-11
Baseline: v5.0.0b6

---

## How to Use This Log

- **New entries go at the top** (reverse chronological order).
- Every entry must include: date, scope summary, changed files, test evidence, commit/PR reference.
- Do not replace evidence with narrative summaries.
- If a claim is not tested, say so.
- This log replaces the following retired documents: `RECOVERY_LEDGER.md`, `RECOVERY_PROGRAM.md`, all `SPRINT_*.md` files, `ARCHITECTURE_PROGRESS_LOG.md`, `ARCHITECTURE_PLAN.md`, `MIGRATION_NOTES.md`, `MPO_META_COGNITION_PROGRESS.md`, `STREAMING_HEADLESS_PROGRESS.md`.

---

## Baseline Promotion History

| Date | From Branch | To Baseline | Reason | Evidence |
|------|-------------|-------------|--------|----------|
| 2026-04-10 | test/2026-04-09-regression-net | release-candidate | Phase 5 regression sentinel | PR #85, merge 71543f9 |
| 2026-04-10 | bugfix/2026-04-09-session-status-normalization | release-candidate | Phase 4 mark_idle() wiring | PR #84, merge 10ded10 |
| 2026-04-10 | bugfix/2026-04-09-result-contract-hardening | release-candidate | Phase 2 COMPLETED handler guard | PR #83, merge 663880e |
| 2026-04-10 | bugfix/2026-04-10-bridge-auto-seed-continuity-v2 | release-candidate | Phase 1b bridge_auto continuity | PR #82, merge bfd05b7 |
| 2026-04-09 | bugfix/2026-04-09-typed-seed-continuity-seam | release-candidate | Phase 1a continuity seam | PR #78, merge ac6b3e7 |
| 2026-04-09 | release-candidate | active clean baseline | Post-PR-75 baseline for recovery program | compare + repo verification |

---

## Active / Pending Work

### Phase 7 — Governance Hardening and Promotion
- **Status:** IN_PROGRESS
- **Packet ID:** ORCH-20260409-007
- **Scope:** Documentation consolidation, governance hardening, promotion criteria.
- **Notes:** This work log and the consolidated doc set are the primary deliverable.

### Phase 6 — Architecture Simplification
- **Status:** BUILT_PENDING_AUDIT
- **Packet ID:** ORCH-20260409-006
- **Commit:** db58392
- **Scope:** Deleted dead ConversationService-queue UI spine: `_start_turn`, `_process_queue`, `_handle_message`, `_refresh_clipboard_text_cache`, `_clipboard_text_snapshot`, `_result_queue` attr, `_clipboard_text_cache` attr, `self.after(_POLL_MS, self._process_queue)` scheduling, 9 unused imports. Net -118 lines in `ui/app.py`.
- **Tests:** 1433 passed, 26 skipped, 2 pre-existing failures. 3 new Phase 6 dead-code canary tests.
- **Identified but out-of-scope:** `self._loop_engine` (always None), `EngineTurnExecutor` (test-only), `loop_engine.py` (deprecated D131).

---

## Completed Work (Reverse Chronological)

---

### 2026-04-10 — Recovery Phase 5: Regression Net
- **Packet ID:** ORCH-20260409-005
- **Branch:** test/2026-04-09-regression-net
- **PR:** #85 — **Commit:** 71543f9
- **Scope:** Three-layer regression sentinel preventing repaired seams from reopening: coverage-map, AST-based source canary (`_context_to_turns` guard), Phase 2+4 cross-seam integration tests.
- **Changed Files:** `tests/test_recovery_sentinel.py` (new, +377, 11 tests)
- **Gate Results:** pytest 1430 passed / 26 skipped / 2 pre-existing failures; ruff clean; mypy 23 pre-existing only
- **Notes:** Total recovery regression coverage after this phase: 65 per-phase tests + 11 sentinel tests = 76 tests protecting Phases 1–4. Sentinel tests complement per-phase tests and catch seam-interaction regressions that isolated tests cannot see.

---

### 2026-04-10 — Recovery Phase 4: Session Completion and Status Normalization
- **Packet ID:** ORCH-20260409-004
- **Branch:** bugfix/2026-04-09-session-status-normalization
- **PR:** #84 — **Commit:** 10ded10
- **Scope:** Wired `self._vm.mark_idle()` into `_finish_session_send()` before `on_session_loaded()` path. No stale "Requesting ..." state after finished runs.
- **Changed Files:** `ui/app.py` (+10), `tests/test_session_status_restoration.py` (new, +218, 8 tests)
- **Gate Results:** pytest 1413 passed / 26 skipped / 2 pre-existing failures; ruff clean; mypy 23 pre-existing only
- **Notes:** `mark_idle()` was defined in `services/viewmodel.py:372` but never called from `ui/app.py`. Gap closed with single-line wiring. Loaded-session path overwrites via `on_session_loaded()` after `mark_idle()`, so both flows land on deterministic final state.

---

### 2026-04-10 — Recovery Phase 3: Live Transcript Render Repair (Verified-Only)
- **Packet ID:** ORCH-20260409-003
- **Branch:** n/a (fixes landed across prior hotfix branches before staged recovery began)
- **Scope:** Stream epoch counter on TranscriptManager prevents stale render interference. Committed boundary mark at `"end-1c"` prevents preview tattooing. Epoch guard in `_render_active_tail`.
- **Tests verified:** `test_stream_epoch.py` (12 tests) + `test_committed_boundary_mark.py` (8 tests) — all pass
- **Notes:** No additional code changes in the 2026-04-10 sprint. Phase 3 fixes were already present on `release-candidate` HEAD.

---

### 2026-04-10 — Recovery Phase 2: Result Contract Hardening
- **Packet ID:** ORCH-20260409-002
- **Branch:** bugfix/2026-04-09-result-contract-hardening
- **PR:** #83 — **Commit:** 663880e
- **Scope:** COMPLETED handler uses `isinstance(_m, dict)` guard before `.get()`. Anomaly warning log added. Terminal fallback hardened.
- **Changed Files:** `ui/app.py` (+14, -2), `tests/test_mission_result_fallback.py` (+94, 6 new tests in `TestCompletedHandlerMetricsGuard`)
- **Gate Results:** pytest 1411 passed / 26 skipped / 2 pre-existing failures; ruff clean; mypy 23 pre-existing only
- **Notes:** Prior Phase 2 terminal fallback hardening landed earlier via a different packet. This packet closed the COMPLETED handler gap at the same seam.

---

### 2026-04-10 — Recovery Phase 1b: Context Continuity Hotfix (Bridge Auto)
- **Packet ID:** ORCH-20260410-008
- **Branch:** bugfix/2026-04-10-bridge-auto-seed-continuity-v2
- **PR:** #82 — **Commit:** bfd05b7
- **Scope:** `bridge_auto()` builds `seed_turns` and threads through both `_make_executor` and `WorkerSession`.
- **Changed Files:** `ui/app.py` (+11), `tests/test_bridge_auto_seed_continuity.py` (new, +311, 3 tests)
- **Gate Results:** pytest 1405 passed / 26 skipped / 2 pre-existing failures; ruff clean; mypy 23 pre-existing only
- **Notes:** Bridge Step does NOT share a construction site with Bridge Auto; Bridge Step delegates to `_start_session_send()` which already uses the Phase 1a fix. Parent-fail / HEAD-pass verified on 2/3 tests.

---

### 2026-04-09 — Recovery Phase 1a: Context Continuity Hotfix (Manual-Send)
- **Packet ID:** ORCH-20260409-001
- **Branch:** bugfix/2026-04-09-typed-seed-continuity-seam
- **PR:** #78 — **Commit:** ac6b3e7
- **Scope:** Typed seed into WorkerSession + ProviderTurnAdapter. `adapt_typed()` with `allow_lossy` guard. `TranscriptManager.get_committed_typed_turns()` accessor.
- **Changed Files:** `core/session.py` (+22), `services/session_turn_adapter.py` (+65, -5), `services/transcript_manager.py` (+11), `ui/app.py` (+15, -1), `tests/test_session_seed_speaker_fidelity.py` (new, +155, 4 tests), `tests/test_b4_phase_a.py` (+12, -8)
- **Gate Results:** All pre-existing pass; 4 new tests pass; ruff 0 new errors; mypy 0 new errors
- **Notes:** Mixed-speaker seed preservation parametrized over `Speaker.__members__`. This packet delivered the typed seed foundation that Phase 1b extended to Bridge Auto.

---

### 2026-04-09 — Recovery Phase 0: Rebaseline and Branch Hygiene
- **Scope:** Confirmed `release-candidate` as the active clean baseline. Froze contaminated hotfix branches as non-authoritative. Verified Sprint B already present and not to be re-run.
- **Notes:** All subsequent recovery phases branch from `release-candidate` only.

---

### 2026-04-06 — Sprint B3.1: Ollama Compliance
- **Branch:** feature/2026-04-06-b3-ollama-compliance
- **Scope:** Ollama parity across the full stack: Speaker.OLLAMA in speaker labels, TTS helpers, bridge rotation, plugin input.

---

### 2026-04-06 — Sprint B3: UX Polish and Routing
- **Branch:** feature/2026-04-06-b3-ux-polish-routing
- **Scope:** UX routing polish for multi-provider workflows.

---

### 2026-04-06 — Sprint B2: Ollama / Gemma Integration
- **Branch:** feature/2026-04-06-ollama-gemma-b2
- **Scope:** Ollama provider adapter and Gemma model integration.

---

### 2026-04-06 — Sprint B1: Provider Kernel Foundation
- **Branch:** feature/2026-04-06-provider-kernel-b1
- **Scope:** Provider kernel foundation enabling multi-provider runtime with registry-based construction.

---

### 2026-04-05 — Sprint A1: Streaming Stabilization / Stop-Preserve
- **Branch:** refactor/2026-04-05-transcript-manager
- **Scope:** Streaming stabilization with TranscriptManager as authoritative source of truth. Stop-preserve for partial text. UI projection layer established.
- **Parent program:** 7-phase streaming/headless architecture plan.

---

### 2026-04-02 — TDC-1 Phase 3 + Operator-Authorized UI Workload
- **Artifact:** atticus_v5_0_0_tdc1_phase3.zip
- **Scope:** Final phase of Tech Debt Cancellation. DEBT-02, VERIFY-010, BUG-007 canceled; DEBT-03 contained (60%); DEBT-06 canceled. Overall TDC-1 completion: 92%.
- **Also delivered:** Help → About ATTICUS dialog, IBM-green ASCII boot screen, FRAMEWORK_VERSION constant, version source discipline.

---

### Pre-April 2026 — Version Migration History

#### v4.6.1 → v4.6.2
- OpenAI catalog filtering and cache upgrade (schema v2 for richer metadata)
- Gemini cleanup: default model → `gemini-2.5-flash`, structured contents, system instructions via `GenerateContentConfig`
- Gate results: 550 passed, ruff 0 errors, mypy 0 errors (44 source files)

#### v4.5.2 → v4.6.0
- Dynamic prompt variables (request-bound, non-destructive templating)

#### v4.0.0a1 → v4.6.1
- CellPack as operator-facing abstraction
- OrchestratorState run-phase tracking
- Module-level singleton registry
- Provider ImportError fallbacks with type:ignore annotations
- Multiple alpha-series sprints building the multi-agent architecture

#### v3.x → v4.0.0a1
- Operator-facing rename from Dual LLM Workbench to ATTICUS
- Memory cells introduced as prompt-initialization foundation
- Gemini added through provider registry pattern
- StrEnum replaces str+Enum (Python 3.11+)
- Deny-by-default secret storage
- Explicit Anthropic API params (no **kwargs dict)
- Explicit package discovery in pyproject.toml

---

## Rules for This Log

1. New entries at the top. Reverse chronological order.
2. Do not replace evidence with narrative summaries.
3. If a change is partially done, record the partial state and what remains.
4. If the operator changes scope mid-sprint, record the change.
5. If a PR is abandoned or superseded, preserve the record; do not delete it.
6. Use `templates/WORK_LOG_ENTRY_TEMPLATE.md` for the entry format.
