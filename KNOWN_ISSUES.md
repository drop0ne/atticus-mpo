# KNOWN_ISSUES.md — ATTICUS v5.0.0b6

Updated: 2026-04-11
Baseline: v5.0.0b6 on `release-candidate`

---

## Open Debt

- **DEBT-02 residual:** ~52 broad `except Exception` catches across project source files (excluding tests and .venv). All annotated with boundary classifications. These are intentional safety nets at SDK, network, daemon, callback, and thread boundaries.
- **DEBT-03:** CodeRunner plugin not sandboxed. Executes user-provided code in the host Python process. Default-off with dual gate (UI + env var).
- **DEBT-06:** Transcript compression pipeline (`apply_transcript_mutation`) implemented but uses a placeholder summarization strategy.

---

## Open Structural Issues (from Deep Research Review, April 2026)

- **Duplicate session-start paths:** Manual send and Bridge Auto use separate startup flows. Both now seed correctly (Recovery Phases 1a/1b), but the duplication remains a maintenance risk. Tracked as `N4` in `ROADMAP.md`.
- **UI wiring gaps:** Some UI controls may reference stale or partially-wired handlers. No systematic audit has been performed. Tracked as `N5` in `ROADMAP.md`.
- **Settings UI:** Functional but ungrouped, uses inconsistent terminology, no advanced toggle. Tracked as `M1` in `ROADMAP.md`.
- **Vestigial code:** `self._loop_engine` attribute (always None), `services/engine_bridge.py::EngineTurnExecutor` (never instantiated in production), `services/loop_engine.py` (deprecated with runtime guard). Identified during Phase 6 but out of scope for that packet.

---

## Known Test Failures (Pre-Existing)

- **test_tts_service::TestWavValidation::test_speak_returns_none_for_invalid_wav** — Intermittent failure in WAV validation path. Non-blocking.
- **test_worker_window::TestCommandDispatch::test_cancel_calls_session** — `_on_cancel` callback NoneType error in test setup. Non-blocking.

---

## Pre-Existing Type Errors

- **MyPy:** 23 pre-existing errors (unchanged by recent sprints). Primarily Entry kwargs and env_diagnostics. No new errors introduced since beta.2.

---

## Under Active Verification

- **Observability completeness:** Wave 1-3 debug finger expansion covers 24 service/provider/persistence classes. Remaining uncovered: `core/types.py`, `core/session_executor.py`, `providers/base.py`.
- **Budget enforcement live-provider verification:** Enforcement logic tested with deterministic cost estimators only; not yet verified with real provider API calls.
- **Tkinter-dependent tests:** `test_transcript_parity.py` imports from `ui.app` (requires Tk); guarded with module-level skip for headless CI.
- **Phase 6 merge:** Architecture simplification (dead code removal) built and tested but pending post-build audit and PR merge.

---

## Recently Resolved (Recovery Program, April 2026)

- **Context continuity (manual-send):** WorkerSession now receives canonical transcript seed via `TranscriptManager.get_committed_typed_turns()`. Phase 1a, PR #78.
- **Context continuity (Bridge Auto):** `bridge_auto()` threads seed_turns through `_make_executor` and `WorkerSession`. Phase 1b, PR #82.
- **Result contract:** Terminal fallback and COMPLETED handler use `isinstance(_m, dict)` guard. Phase 2, PR #83.
- **Render duplication:** Stream epoch counter and committed boundary mark at `"end-1c"` prevent preview tattooing. Phase 3 (verified-only).
- **Session status:** `mark_idle()` wired into `_finish_session_send()`. Phase 4, PR #84.
- **Regression net:** 76 targeted tests (65 per-phase + 11 sentinel) protect Phases 1–4. Phase 5, PR #85.
- **Dead code removal:** Legacy ConversationService-queue UI spine removed (net -118 lines). Phase 6, pending merge.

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

## Gate Summary (Last Full Run)

| Gate | Status |
|------|--------|
| **pytest** | ~1433 passed, 26 skipped, 2 pre-existing failures |
| **ruff** | PASS — 0 errors |
| **mypy** | 23 pre-existing errors only; 0 new |

---

## Active Risks

| Risk ID | Description | Severity | Mitigation | Status |
|---------|-------------|----------|------------|--------|
| R-01 | Branch contamination reintroduces stale `ui/app.py` behavior | High | Branch from `release-candidate` only | OPEN |
| R-02 | Context continuity fix accidentally re-commits old turns | High | Read-only seeding + regression test | MITIGATED |
| R-03 | Render/continuity bugs mixed into single patch, blurring causality | High | Separate packets per failure class | MITIGATED |
| R-04 | Mission-result hardening misses a fallback path | Medium | Explicit terminal-state audit | MITIGATED |
| R-05 | Work marked done without post-build audit | Medium | Evidence fields required before COMPLETE | OPEN |
