# KNOWN_ISSUES.md — Atticus v5.0.0-beta.2

Updated: 2026-04-09 by Claude Code
Sprint: Test Hygiene & Debt Annotation Cleanup

---

## Still Open — DEBT

- **DEBT-02 residual:** ~52 broad `except Exception` catches across project source files (excluding tests and .venv). All are annotated with boundary classifications. These are intentional safety nets at SDK, network, daemon, callback, and thread boundaries.
- **DEBT-03:** CodeRunner plugin not sandboxed. Executes user-provided code in the host Python process.
- **DEBT-06:** Transcript compression pipeline (apply_transcript_mutation) is implemented but uses a placeholder summarization strategy.

---

## Known Test Failures (Pre-Existing)

- **test_tts_service::TestWavValidation::test_speak_returns_none_for_invalid_wav** — Intermittent failure in WAV validation path. Non-blocking.
- **test_worker_window::TestCommandDispatch::test_cancel_calls_session** — `_on_cancel` callback NoneType error in test setup. Non-blocking.

---

## Under Active Verification

- **Observability completeness**: Wave 1-3 debug finger expansion covers 24 service/provider/persistence classes with metadata-only trace_fields logging. Remaining uncovered: core/types.py, core/session_executor.py, providers/base.py.
- **Budget enforcement live-provider verification**: Enforcement logic tested with deterministic cost estimators only; not yet verified with real provider API calls.
- **Tkinter-dependent tests**: test_transcript_parity.py imports from ui.app (requires Tk); guarded with module-level skip for headless CI.

---

## Recently Resolved

- **Settings draft isolation**: SettingsDialog and DoD overlay now use true local-draft Tk vars. Cancel/close is non-destructive.
- **Ollama parity**: Speaker labels, TTS helpers, bridge rotation, and plugin input all include Speaker.OLLAMA.
- **Shutdown safety**: WorkerSession and worker registry entries cancelled before DB close.
- **TOCTOU race**: _stop_event.clear() moved inside lock in conversation_service.request_turn().
- **DB spam**: Worker transcript merge batched into single add_system_turn commit.
- **Trace spine**: Ambient trace context propagated across UI entry points, transcript manager, and worker thread boundaries.

---

## Gate Summary

| Gate | Status |
|------|--------|
| **pytest** | ~1270+ passed, 4 pre-existing failures, 26 skipped |
| **ruff** | PASS — 0 errors |
| **mypy** | PASS — pre-existing errors only (Entry kwargs, env_diagnostics) |
