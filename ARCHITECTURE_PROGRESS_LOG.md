# ARCHITECTURE PROGRESS LOG

## Document Control
- Current Version: v5.0.0b6
- Target Version: TDC-1 lane (concluded) + queued UI workload
- Schema Version: 8
- Updated: 2026-04-02
- Sprint: TDC-1 Phase 3 + Operator-Authorized UI Workload (Mixed Sprint)
- Owner Node: Claude Opus 4.6 (Builder)
- Artifact: atticus_v5_0_0_tdc1_phase3.zip

## Overall Completion
- Overall TDC-1 completion: 92%
- Current phase completion: 100%
- Current sprint completion: 100%
- Note: This sprint included operator-authorized queued UI/boot work after debt priorities.

### TDC-1 Completion Derivation
| Item | Status | Score |
|------|--------|-------|
| DEBT-02 | Canceled | 1.0 |
| VERIFY-010 | Canceled | 1.0 |
| BUG-007 | Canceled | 1.0 |
| DEBT-03 | Contained | 0.6 |
| DEBT-06 | Canceled | 1.0 |
| **Total** | | **4.6 / 5.0 = 92%** |

## Architecture Layout
- UI Layer: **expanded** — boot_screen.py added (1 new module); About dialog added to app.py Help menu
- Service Layer: preserved
- Core Layer: session.py — compression added; profiles.py — max_transcript_depth; types.py — FRAMEWORK_VERSION
- Provider Layer: preserved
- Persistence Layer: preserved (Schema 8)
- Plugin Layer: plugins/base.py — SandboxExecutor contract; code_runner — runtime warning

## Change Log

### 2026-04-02 — TDC-1 Phase 3 + UI Workload (Mixed Sprint)
- Summary: Completed final debt targets (DEBT-03 containment, DEBT-06 compression). Implemented operator-authorized UI workload: About dialog, IBM-green boot screen, FRAMEWORK_VERSION constant.
- Files changed (debt):
  - `plugins/base.py` — SandboxExecutor protocol + 7-requirement sandbox contract
  - `plugins/builtins/code_runner_plugin.py` — log.warning before unsandboxed execution
  - `core/profiles.py` — max_transcript_depth field
  - `core/session.py` — _compress_transcript_if_needed() sliding-window method
- Files changed (UI workload):
  - `core/types.py` — FRAMEWORK_VERSION constant added
  - `ui/boot_screen.py` — NEW: IBM-green ASCII boot splash with progress bar and streaming log
  - `ui/app.py` — BootScreen integration in __init__; _show_about() method; About menu entry in Help
- Tests added:
  - `tests/test_tdc1_phase3.py` — 26 tests total: DEBT-03 (6), DEBT-06 (7), version discipline (3), About dialog (4), boot screen (6)
- Gates:
  - pytest: 935 passed, 67 skipped
  - ruff: 0 errors
  - mypy: 0 errors (67 source files)
- Risks: None — boot screen uses standard Tkinter Toplevel; About dialog is static
- Blockers: None
- Next action: Pivot to RC verification lane

### Prior Sprints
- Phase 2 (2026-04-02): BUG-007 canceled, DEBT-02 canceled — 909 tests
- Phase 1 (2026-04-01): VERIFY-010 canceled, DEBT-02 started — 902 tests

## Current Blockers
- None — TDC-1 concluded, UI workload delivered

## Next Planned Work
- Next lane: RC verification from v5.0.0b6 (Lane A)
- Deferred: DEBT-03 full OS-level sandbox
