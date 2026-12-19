# KNOWN_ISSUES.md — ATTICUS v5.1.0b5

Updated: 2026-12-19
Build under verification: v5.1.0b5

---

## Open Debt

- **DEBT-02 residual:** ~52 broad `except Exception` catches across project source files (excluding tests and .venv). All annotated with boundary classifications. These are intentional safety nets at SDK, network, daemon, callback, and thread boundaries.
- **DEBT-03:** CodeRunner plugin not sandboxed. Executes user-provided code in the host Python process. Default-off with dual gate (UI + env var).
- **DEBT-06:** Transcript compression pipeline (`apply_transcript_mutation`) implemented but uses a placeholder summarization strategy.

---

## Open Structural Issues (from Deep Research Review, April 2026)

- **~~Duplicate session-start paths:~~** Resolved. Manual send and Bridge Auto now share `_build_adapter()` and `_launch_headless_session()` as a single authoritative startup seam (ORCH-20260411-012). 6 regression tests prove shared authority. Tracked as `N4` in `ROADMAP.md`.
- **~~UI wiring gaps:~~** Resolved. Systematic audit of 55+ controls performed. Dead LoopEngine handler spine (7 methods) removed. All send/bridge controls verified as routing through unified WorkerSession authority seam. 13 operator-truth regression tests added. Tracked as `N5` in `ROADMAP.md`. Governed by: ORCH-20260411-013
- **Settings UI:** Functional but ungrouped, uses inconsistent terminology, no advanced toggle. Tracked as `M1` in `ROADMAP.md`. Governed by: ORCH-20260411-014
- **Vestigial code (reduced):** `self._loop_engine` attribute and 7 dead LoopEngine callbacks removed by ORCH-20260411-013. Remaining: `services/engine_bridge.py::EngineTurnExecutor` (never instantiated in production), `services/loop_engine.py` (deprecated with runtime guard, still imported for `TurnMetrics`). Identified during Phase 6; partially resolved.

---

## Desktop migration

- Prior native and Tk Worker labels without verifiable source receipts remain in local history. They are excluded from automatic provider input. The legacy Tk Worker window still produces unverified labels. Inspect them locally before deliberately quoting any passage.
- Failed native completion saves can be retried while the result window remains open. Closing the window loses unsaved staging. When a usage write fails, retry uses measurements only. If SQLite also refuses the pending entry, the unresolved measurement can survive store replacement for the same file in the running process. Process loss can still destroy it. Resolve storage errors before closing the application.

- Native detached workers share one active provider slot with manual turns and Bridge Auto. Stop and close are cooperative and may wait for a blocked provider request. Worker results stay in memory until handoff. Known usage and explicit handoffs already saved to the parent survive discard.


- Installer acceptance on the operator’s Windows machine includes rerunning setup, opening each desktop, reopening an existing session and reading a positive process working set. PR #105 exposed the Windows RSS diagnostic failure. The corrective tests exercise both Windows APIs and retain the positive-memory assertion.

- The PySide6 workbench covers manual turns, single-step rotation, bounded Bridge Auto and session workflows. The roadmap lists controls still available only in the Tk console.
- Qt supports run-only changes and explicit saves of provider and turn settings. The configuration file and OS credential store are separate writes. If a save reports a failure, check its status and retry before relying on the settings after restart. Full profile management remains in the Tk console.
- Qt automated checks cover offscreen Linux and simulated providers. Native Windows presentation and real provider behavior require separate acceptance.
- Interrupted streams retain received text. The desktop currently reports partial status in the UI. Rows in the turns table have no completion flag. Native Auto records completion and nullable usage in a separate schema-9 audit receipt. Manual and Step turns retain their existing behavior.
- Outside the strict Auto path, the common conversation service logs an append failure and can retain an in-memory turn that was never saved. A follow-up should surface a durable-write failure to the operator and cover response/usage consistency.

## Under Active Verification

- **MPO-DEV-206 remains open.** A simulated assistant append failure in ordinary Send and Step left a response visible in memory with usage recorded, but only the draft survived reopening. R5 does not change ordinary response persistence.
- **MPO-DEV-202 R5 awaits independent review.** The Manager confirmed M1–M8 and withheld revision 6 acceptance on M9–M14. Revision 7 on PR #112 addresses spending at launch, closed Worker stores, desktop request lifetime, failed usage writes, persistent Auto discrepancies and immediate continuation. Independent replay and eligible GitHub approval remain separate. Only new Operator authorization can lift the merge hold.
- **Usage recovery.** Keep the controller alive and polling until terminal reconciliation. Close may wait on a blocked transport. Preserve the store and avoid resending after a failed usage write. The local billing-only retry is a store API. It has no dedicated desktop button. A failed Auto save retains its negative acknowledgement. Same-process file ownership cannot guarantee recovery of unwritten counts after process loss, coordinate other processes or reconstruct erased evidence.
- **Desktop scope.** Tk retains its existing autonomous loop. The initial finite check and event drain do not turn it into the acknowledged Qt Auto scheduler. Provider estimates require actual measurements. A cancelled operation may have no measurable result. No live-provider or physical Windows acceptance is implied.
- **Reset recovery.** Finish or discard active work and wait for terminal polling before clearing history. If the reset outcome cannot be read, restore database access and reload. Do not issue another clear or resend the request as a recovery step. Local ownership coordinates stores in the same process. It requires the run controller to remain alive through final accounting.
- **Historical amounts and evidence.** Five of eight synthetic histories produced by revision 4 still differ from the current catalog at exact equality across four routes (20 of 96 decisions). Keep the recorded estimates unchanged pending a separate upgrade decision. New Auto confirmations detect inconsistencies against retained evidence. They cannot reconstruct erased history or establish the integrity of a database that has lost all relevant records.
- **Spending limits.** A finite paid request can consume more than the remaining allowance. The gate checks incurred estimates before the next dispatch. It has no reservation system. SQLite still stores REAL totals. Existing estimates and missing history are never repriced or repaired. If the current evidence cannot be verified, preserve it and reconcile locally before retrying. An active transaction or a busy or stale SQLite connection can prevent verification.
- **Tcl lifecycle observation.** A passing Windows status-label test reported interpreter collection outside the creating thread. A synthetic cycle reproduced the warning. The cause in the desktop application remains unconfirmed. Compare teardown modes with warnings visible separately from the accounting review.
- **Local operation remains a goal.** Check the actual endpoint before sending. A configured Ollama connection can point to another machine.
- Malformed or contradictory Worker charges and unrepresentable totals block further finite paid use. Recovery never rewrites damaged history. A failed charge can be retried only from trustworthy measurements. Preserve evidence for review if retry fails.
- R4 limits ordinary exports to eligible content. Visible legacy Tk passages can remain in local exports. Old system labels still need conservative interpretation where receipts are absent. Physical OS clipboard and real provider fidelity remain operator checks.

- **Observability completeness:** Wave 1-3 debug finger expansion covers 24 service/provider/persistence classes. Remaining uncovered: `core/types.py`, `core/session_executor.py`, `providers/base.py`.
- **Budget enforcement live-provider verification:** Enforcement logic tested with deterministic cost estimators only; not yet verified with real provider API calls.
- **Tkinter-dependent tests:** `test_transcript_parity.py` imports from `ui.app` (requires Tk); guarded with module-level skip for headless CI.

---

## Recently Resolved (Recovery Program, April 2026)

- **Context continuity (manual-send):** WorkerSession now receives canonical transcript seed via `TranscriptManager.get_committed_typed_turns()`. Phase 1a, PR #78.
- **Context continuity (Bridge Auto):** `bridge_auto()` threads seed_turns through `_make_executor` and `WorkerSession`. Phase 1b, PR #82.
- **Result contract:** Terminal fallback and COMPLETED handler use `isinstance(_m, dict)` guard. Phase 2, PR #83.
- **Render duplication:** Stream epoch counter and committed boundary mark at `"end-1c"` prevent preview tattooing. Phase 3 (verified-only).
- **Session status:** `mark_idle()` wired into `_finish_session_send()`. Phase 4, PR #84.
- **Regression net:** 76 targeted tests (65 per-phase + 11 sentinel) protect Phases 1–4. Phase 5, PR #85.
- **Dead code removal:** Legacy ConversationService-queue UI spine removed (net -118 lines). Phase 6, PR #86.

---

## SQLite upgrade recovery

The December 3 migration fix keeps each schema change and its version marker in one transaction. A failed upgrade can retry after the cause is cleared. A database damaged by an earlier partial upgrade needs an assessment of its actual tables, indexes and version marker before recovery.

---

## Recently Resolved (Earlier Sprints)

- **Settings draft isolation:** SettingsDialog and DoD overlay use true local-draft Tk vars. Cancel/close is non-destructive.
- **Ollama parity:** Speaker labels, TTS helpers, bridge rotation, and plugin input all include Speaker.OLLAMA.
- **Shutdown safety:** WorkerSession and worker registry entries cancelled before DB close.
- **TOCTOU race:** `_stop_event.clear()` moved inside lock in `conversation_service.request_turn()`.
- **DB spam:** Worker transcript merge batched into single `add_system_turn` commit.
- **Trace spine:** Ambient trace context propagated across UI entry points, transcript manager, and worker thread boundaries.
- **TDC-1:** Tech Debt Cancellation completed at 92% (DEBT-02 canceled, VERIFY-010 canceled, BUG-007 canceled, DEBT-06 canceled, DEBT-03 contained).

---

## Earlier Qt workbench verification (December 3, 2026)

| Gate | Status |
|------|--------|
| **pytest** | 1,545 passed, 25 skipped, 0 failed (Linux virtual display, Qt extra installed, 2026-12-03) |
| **ruff** | PASS — 0 errors |
| **mypy** | PASS — 89 source files |

---

## Active Risks

| Risk ID | Description | Severity | Mitigation | Status |
|---------|-------------|----------|------------|--------|
| R-01 | Branch contamination reintroduces stale `ui/app.py` behavior | High | Branch from `release-candidate` only | OPEN |
| R-02 | Context continuity fix accidentally re-commits old turns | High | Read-only seeding + regression test | MITIGATED |
| R-03 | Render/continuity bugs mixed into single patch, blurring causality | High | Separate packets per failure class | MITIGATED |
| R-04 | Mission-result hardening misses a fallback path | Medium | Explicit terminal-state audit | MITIGATED |
| R-05 | Work marked done without post-build audit | Medium | Evidence fields required before COMPLETE | OPEN |
