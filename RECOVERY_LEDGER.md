# ATTICUS Recovery Ledger

Updated: 2026-04-10
Baseline: release-candidate
Tracking Branch: orchestration/2026-04-09-recovery-program-ledger
Purpose: completion tracking for the staged repo recovery program

---

## How to Use This Ledger

This file is the completion ledger for `RECOVERY_PROGRAM.md`.

It exists for one reason: volunteers, reviewers, and the operator need a single place to answer these questions quickly:

- What phase are we in?
- What is actually complete?
- What is only planned?
- What evidence proves completion?
- What branch, packet, PR, or commit delivered the work?
- What is blocked, and by what?

If a fix is not recorded here, it should be treated as **not yet accepted as baseline truth**.

---

## Status Vocabulary

- `PLANNED` — defined but not started
- `IN_REVIEW` — under review before build
- `APPROVED_FOR_BUILD` — operator-approved and ready for the writer
- `IN_PROGRESS` — active build work underway
- `BUILT_PENDING_AUDIT` — built but not yet post-build audited
- `COMPLETE` — accepted into baseline
- `BLOCKED` — cannot proceed without dependency or decision
- `WAIVED` — intentionally skipped by operator decision

---

## Phase Tracker

| Phase | Title | Status | Priority | Owner | Packet ID | Branch | PR | Commit / SHA | Evidence | Notes |
|------|-------|--------|----------|-------|-----------|--------|----|--------------|----------|-------|
| 0 | Rebaseline and Branch Hygiene | COMPLETE | P0 | Operator + ATTICUS-BUILD-NODE | — | release-candidate | — | n/a | pre-flight gates on every packet | Verified on each phase cut from release-candidate |
| 1a | Context Continuity Hotfix (manual-send) | COMPLETE | P0 | ATTICUS-BUILD-NODE (Claude Code) | ORCH-20260409-001 | bugfix/2026-04-09-typed-seed-continuity-seam | #78 | ac6b3e7 | tests/test_session_seed_speaker_fidelity.py (4 tests) | Typed seed into WorkerSession + ProviderTurnAdapter; `adapt_typed()` + `allow_lossy` guard; `TranscriptManager.get_committed_typed_turns()` |
| 1b | Context Continuity Hotfix (bridge_auto) | COMPLETE | P0 | ATTICUS-BUILD-NODE (Claude Code) | ORCH-20260410-008 | bugfix/2026-04-10-bridge-auto-seed-continuity-v2 | #82 | bfd05b7 | tests/test_bridge_auto_seed_continuity.py (3 tests) | Follow-up: bridge_auto() also threads seed_turns through _make_executor + WorkerSession |
| 2 | Result Contract Hardening | COMPLETE | P0 | ATTICUS-BUILD-NODE (Claude Code) | ORCH-20260409-002 | bugfix/2026-04-09-result-contract-hardening | #83 | 663880e | tests/test_mission_result_fallback.py (30 tests) | Terminal fallback `isinstance(_m, dict)` + COMPLETED handler metrics guard + anomaly warning log |
| 3 | Live Transcript Render Repair | COMPLETE | P1 | ATTICUS-BUILD-NODE (Claude Code) | ORCH-20260409-003 | (landed across multiple prior hotfix branches) | n/a | n/a | tests/test_stream_epoch.py (12 tests) + tests/test_committed_boundary_mark.py (8 tests) | Stream epoch counter on TranscriptManager; committed_end_mark placed at `"end-1c"` not `tk.END`; epoch guard in `_render_active_tail` |
| 4 | Session Completion and Status Normalization | COMPLETE | P1 | ATTICUS-BUILD-NODE (Claude Code) | ORCH-20260409-004 | bugfix/2026-04-09-session-status-normalization | #84 | 10ded10 | tests/test_session_status_restoration.py (8 tests) | `self._vm.mark_idle()` wired into `_finish_session_send()` before `on_session_loaded()` |
| 5 | Regression Net | COMPLETE | P1 | ATTICUS-BUILD-NODE (Claude Code) | ORCH-20260409-005 | test/2026-04-09-regression-net | #85 | 71543f9 | tests/test_recovery_sentinel.py (14 tests) | Three-layer sentinel: coverage-map + source canary (AST-based `_context_to_turns` guard) + Phase 2+4 cross-seam integration |
| 6 | Architecture Simplification | BUILT_PENDING_AUDIT | P2 | ATTICUS-BUILD-NODE (Claude Code) | ORCH-20260409-006 | refactor/2026-04-09-architecture-simplification | (pending) | db58392 | tests/test_recovery_sentinel.py::TestPhase6DeadCodeCanary (3 tests) | Deleted dead ConversationService-queue UI spine: `_start_turn`, `_process_queue`, `_handle_message`, `_result_queue`, clipboard helpers, unused imports. Net -118 lines. |
| 7 | Governance Hardening and Promotion | IN_PROGRESS | P2 | ATTICUS-BUILD-NODE (Claude Code) | ORCH-20260409-007 | docs/2026-04-09-governance-hardening-promotion | (pending) | (pending) | ledger evidence + promotion rules | This entry itself |

---

## Per-Phase Completion Checklist

Copy this block under the relevant phase when work begins.

```md
### Phase X — <title>
- Status:
- Packet ID:
- Target Branch:
- Reviewer Passes:
  - ChatGPT:
  - Gemini:
  - Claude Review:
  - Operator:
- Builder:
- Start Date:
- End Date:
- Changed Files:
  - 
- Tests Run:
  - `pytest`
  - `ruff check .`
  - `mypy .`
- Acceptance Criteria:
  - 
- Evidence:
  - commit:
  - pr:
  - audit note:
- Regressions Observed:
  - 
- Notes:
  - 
```

---

## Completed Phase Evidence

The blocks below are filled-in completion records for phases that
have reached accepted baseline.  Per the rules below, a phase may
only move from these records into a later "Baseline Promotion
History" row when all evidence fields are present and the
acceptance criteria have been verified against the actual diff and
test output.

### Phase 1a — Context Continuity Hotfix (manual-send)
- Status: COMPLETE
- Packet ID: ORCH-20260409-001
- Target Branch: bugfix/2026-04-09-typed-seed-continuity-seam
- Builder: Claude Code (ATTICUS-BUILD-NODE)
- Start Date: 2026-04-09
- End Date: 2026-04-09
- Changed Files:
  - core/session.py (+22) — added `seed_turns` kwarg + property
  - services/session_turn_adapter.py (+65, -5) — `adapt_typed()`, `allow_lossy` guard, `seed_turns` in `ProviderTurnAdapter`
  - services/transcript_manager.py (+11) — `get_committed_typed_turns()` accessor
  - ui/app.py (+15, -1) — `_start_session_send()` builds and threads the seed
  - tests/test_session_seed_speaker_fidelity.py (new, +155, 4 tests)
  - tests/test_b4_phase_a.py (+12, -8) — 8 legacy callers updated with `allow_lossy=True`
- Tests Run:
  - `pytest` — all pre-existing pass; 4 new tests pass
  - `ruff check .` — 0 new errors on modified files
  - `mypy .` — 0 new errors on modified source files
- Acceptance Criteria: all passed. Parent-fail / HEAD-pass verified.
- Evidence:
  - commit: ac6b3e7 (merge)
  - pr: #78
  - audit note: Mixed-speaker seed preservation parametrized over `Speaker.__members__`
- Notes: This packet delivered the ORCH-20260409-001 typed seed foundation that ORCH-20260410-008 (Phase 1b) extended to Bridge Auto.

### Phase 1b — Context Continuity Hotfix (Bridge Auto follow-up)
- Status: COMPLETE
- Packet ID: ORCH-20260410-008
- Target Branch: bugfix/2026-04-10-bridge-auto-seed-continuity-v2
- Builder: Claude Code (ATTICUS-BUILD-NODE)
- Start Date: 2026-04-10
- End Date: 2026-04-10
- Changed Files:
  - ui/app.py (+11) — `bridge_auto()` builds `seed_turns` and threads through both `_make_executor` and `WorkerSession`
  - tests/test_bridge_auto_seed_continuity.py (new, +311, 3 tests)
- Tests Run:
  - `pytest` — 1405 passed, 26 skipped, 2 pre-existing unrelated failures
  - `ruff check .` — clean on modified files
  - `mypy .` — same 23 pre-existing errors; 0 new
- Acceptance Criteria: all passed. Parent-fail / HEAD-pass verified on 2/3 tests (3rd test is a WorkerSession direct-construction test that passes on both parents since it uses the ORCH-20260409-001 foundation).
- Evidence:
  - commit: bfd05b7 (merge)
  - pr: #82
  - audit note: Bridge Auto first-turn continuity + no-recommit durability guard
- Notes: Shared-site finding — Bridge Step does NOT share a construction site with Bridge Auto; Bridge Step delegates to `_start_session_send()` which already uses the ORCH-20260409-001 fix.

### Phase 2 — Result Contract Hardening
- Status: COMPLETE
- Packet ID: ORCH-20260409-002
- Target Branch: bugfix/2026-04-09-result-contract-hardening
- Builder: Claude Code (ATTICUS-BUILD-NODE)
- Start Date: 2026-04-10
- End Date: 2026-04-10
- Changed Files:
  - ui/app.py (+14, -2) — Phase 2 harden: COMPLETED handler uses `isinstance(_m, dict)` guard before `.get()`
  - tests/test_mission_result_fallback.py (+94) — 6 new `TestCompletedHandlerMetricsGuard` tests
- Tests Run:
  - `pytest` — 1411 passed, 26 skipped, 2 pre-existing unrelated failures
  - `ruff check .` — clean on modified files
  - `mypy .` — same 23 pre-existing errors; 0 new
- Acceptance Criteria: all passed. Parent-fail / HEAD-pass verified: source regression test fails on parent, passes on HEAD.
- Evidence:
  - commit: 663880e (merge)
  - pr: #83
  - audit note: Terminal fallback was already hardened earlier in Phase 2 with `isinstance(_m, dict)`; this packet closed the COMPLETED handler gap at the same seam.
- Notes: Prior Phase 2 work (terminal fallback hardening) landed earlier via a different packet; this packet closed the final gap. Both paths now use the same guard pattern.

### Phase 3 — Live Transcript Render Repair
- Status: COMPLETE (verified-only on 2026-04-10)
- Packet ID: ORCH-20260409-003
- Target Branch: n/a (Phase 3 work landed across several prior hotfix branches before the staged recovery sprint began)
- Builder: Claude Code (ATTICUS-BUILD-NODE)
- Start Date: before 2026-04-10
- End Date: before 2026-04-10
- Changed Files (pre-existing on release-candidate HEAD at audit time):
  - services/transcript_manager.py — `_stream_epoch` counter + `stream_epoch` property
  - ui/app.py — `_poll_active_session` captures epoch snapshot; `_render_active_tail` verifies epoch before render; committed boundary mark uses `"end-1c"` placement
  - tests/test_stream_epoch.py (12 tests) — epoch lifecycle + double-commit prevention + source canary
  - tests/test_committed_boundary_mark.py (8 tests) — end-1c invariant + cleanup correctness
- Tests Run:
  - `pytest tests/test_stream_epoch.py tests/test_committed_boundary_mark.py` — 20/20 pass
- Acceptance Criteria: all passed.
- Evidence:
  - commit: (integrated across multiple earlier PRs; verified present on release-candidate HEAD)
  - pr: n/a
  - audit note: Verified on 2026-04-10 as part of sprint directive execution. Phase 3 fixes are in baseline with comprehensive regression coverage.
- Notes: Phase 3 was verified-only in the 2026-04-10 sprint — no additional code change needed.

### Phase 4 — Session Completion and Status Normalization
- Status: COMPLETE
- Packet ID: ORCH-20260409-004
- Target Branch: bugfix/2026-04-09-session-status-normalization
- Builder: Claude Code (ATTICUS-BUILD-NODE)
- Start Date: 2026-04-10
- End Date: 2026-04-10
- Changed Files:
  - ui/app.py (+10) — wired `self._vm.mark_idle()` call into `_finish_session_send()` before the `on_session_loaded()` path
  - tests/test_session_status_restoration.py (new, +218, 8 tests)
- Tests Run:
  - `pytest` — 1413 passed, 26 skipped, 2 pre-existing unrelated failures
  - `ruff check .` — clean on modified files
  - `mypy .` — same 23 pre-existing errors; 0 new
- Acceptance Criteria: all passed. Parent-fail / HEAD-pass verified for 2 source-regression tests.
- Evidence:
  - commit: 10ded10 (merge)
  - pr: #84
  - audit note: `mark_idle()` was defined in `services/viewmodel.py:372` but never called from `ui/app.py` before this packet. Gap closed with a single-line wiring + explanatory comment.
- Notes: The loaded-session path overwrites status via `on_session_loaded()` (which runs after `mark_idle()`), so both loaded-session and no-session flows land on deterministic final state.

### Phase 5 — Regression Net
- Status: COMPLETE
- Packet ID: ORCH-20260409-005
- Target Branch: test/2026-04-09-regression-net
- Builder: Claude Code (ATTICUS-BUILD-NODE)
- Start Date: 2026-04-10
- End Date: 2026-04-10
- Changed Files:
  - tests/test_recovery_sentinel.py (new, +377, 11 tests)
- Tests Run:
  - `pytest` — 1430 passed, 26 skipped, 2 pre-existing unrelated failures
  - `ruff check .` — clean on modified files
  - `mypy .` — same 23 pre-existing errors; 0 new
- Acceptance Criteria: all passed.
- Evidence:
  - commit: 71543f9 (merge)
  - pr: #85
  - audit note: Three-layer sentinel (coverage-map, AST-based source canary, Phase 2+4 cross-seam integration) does not duplicate per-phase tests — it complements them and catches seam-interaction regressions that isolated tests cannot see.
- Notes: Total recovery regression coverage after this phase: 65 per-phase tests + 11 sentinel tests = 76 tests protecting Phases 1-4.

### Phase 6 — Architecture Simplification
- Status: BUILT_PENDING_AUDIT (as of 2026-04-10)
- Packet ID: ORCH-20260409-006
- Target Branch: refactor/2026-04-09-architecture-simplification
- Builder: Claude Code (ATTICUS-BUILD-NODE)
- Start Date: 2026-04-10
- End Date: 2026-04-10 (pending merge)
- Changed Files:
  - ui/app.py (net -118 lines) — deleted self-referentially dead ConversationService-queue UI spine: `_start_turn`, `_process_queue`, `_handle_message`, `_refresh_clipboard_text_cache`, `_clipboard_text_snapshot`, `_result_queue` attr, `_clipboard_text_cache` attr, `self.after(_POLL_MS, self._process_queue)` scheduling, 9 unused imports (`queue`, `cast`, `RESULT_QUEUE_MAXSIZE`, `resolve_prompt_config_for_request`, 5 WorkerMessage TypedDict imports). Updated module docstring.
  - tests/test_b4_hotfix.py — renamed `test_legacy_stream_done_routes_through_transcript_manager` → `test_stream_done_routes_through_transcript_manager` and updated assertion to be call-site agnostic
  - tests/test_recovery_sentinel.py (+) — added `TestPhase6DeadCodeCanary` (3 tests) preventing accidental re-introduction of removed symbols/imports and asserting the canonical send spine is WorkerSession
- Tests Run:
  - `pytest` — 1433 passed, 26 skipped, 2 pre-existing unrelated failures
  - `ruff check .` on modified files — clean; parent had 19 `tests/test_b4_hotfix.py` errors, HEAD has 18 (reduced pre-existing count by 1)
  - `mypy .` — same 23 pre-existing errors; 0 new
- Acceptance Criteria:
  - ✓ Targeted behavior has one clear authoritative runtime/control path (WorkerSession)
  - ✓ Earlier repaired behavior remains intact (Phases 1-5 regression tests all still pass)
  - ✓ Regression coverage for earlier seams remains passing
  - ✓ No persistence/schema files touched
  - ✓ No new feature behavior introduced
- Evidence:
  - commit: db58392
  - pr: (pending)
  - audit note: Dead-code deletion supported by 4-layer static evidence — (1) all 6 send button handlers route through `_start_session_send`/`bridge_auto`/`_launch_worker_session`, none call `_start_turn`; (2) `_start_turn` is only called from `_handle_message`'s continue_auto branch inside the never-populated queue cycle; (3) `_result_queue` is only written to from inside `_start_turn` itself; (4) all dead-symbol imports had no other consumers in the UI layer.
- Notes: Out-of-scope items identified during the audit (not touched in this packet):
  - `self._loop_engine` attribute is always None in practice — a similar vestigial pattern but requires a separate packet if targeted for removal
  - `services/engine_bridge.py::EngineTurnExecutor` is never instantiated in production — only tested. Removal is a separate scope item
  - `services/loop_engine.py` is deprecated (D131) with runtime guard

### Phase 7 — Governance Hardening and Promotion
- Status: IN_PROGRESS (this ledger update is the deliverable)
- Packet ID: ORCH-20260409-007
- Target Branch: docs/2026-04-09-governance-hardening-promotion
- Builder: Claude Code (ATTICUS-BUILD-NODE)
- Start Date: 2026-04-10
- End Date: (pending)
- Changed Files:
  - RECOVERY_LEDGER.md — this file; phase tracker updated from PLANNED→COMPLETE/BUILT_PENDING_AUDIT/IN_PROGRESS; per-phase completion evidence blocks filled; promotion history entries added
- Tests Run:
  - Documentation consistency review — pending
  - `ruff check .` — N/A (docs-only change)
  - `mypy .` — N/A (docs-only change)
- Acceptance Criteria:
  - Promotion criteria are explicit (documented in this file and RECOVERY_PROGRAM.md)
  - Completion evidence expectations are explicit (this file's Minimum Evidence section)
  - Recovery packet and ledger flow aligned
  - No runtime behavior changed
  - No persistence/schema files touched
- Evidence:
  - commit: (pending)
  - pr: (pending)
  - audit note: Docs-only update. Brings the ledger into alignment with the actual Phase 1-6 completion state so future volunteers can audit sprint progress without reconstructing from chat memory.
- Notes: This ledger refresh reflects the state at 2026-04-10 after the staged sprint. Phase 6 is listed as BUILT_PENDING_AUDIT until the PR merges; Phase 7 is listed as IN_PROGRESS until this ledger commit itself merges.

---

## Active Risks

| Risk ID | Description | Phase Exposure | Severity | Mitigation | Status |
|--------|-------------|----------------|----------|------------|--------|
| R-01 | Branch contamination reintroduces stale `ui/app.py` behavior | 0-7 | High | branch from `release-candidate` only | OPEN |
| R-02 | Context continuity fix accidentally re-commits old turns | 1 | High | read-only seeding + regression test | OPEN |
| R-03 | Render bug gets mixed into continuity patch and blurs causality | 1, 3 | High | keep packets separate | OPEN |
| R-04 | Mission-result hardening misses a fallback path | 2 | Medium | explicit terminal-state audit | OPEN |
| R-05 | Volunteers mark work as done without post-build audit | 0-7 | Medium | require evidence fields before COMPLETE | OPEN |

---

## Baseline Promotion History

| Date | From Branch | To Baseline | Reason | Evidence |
|------|-------------|-------------|--------|----------|
| 2026-04-09 | release-candidate | active clean baseline | post-PR-75 baseline referenced by recovery program | compare + repo verification |
| 2026-04-09 | bugfix/2026-04-09-typed-seed-continuity-seam | release-candidate | Phase 1a continuity seam complete; gates green | PR #78, merge ac6b3e7, `test_session_seed_speaker_fidelity.py` (4 tests) |
| 2026-04-10 | bugfix/2026-04-10-bridge-auto-seed-continuity-v2 | release-candidate | Phase 1b bridge_auto continuity follow-up; gates green | PR #82, merge bfd05b7, `test_bridge_auto_seed_continuity.py` (3 tests) |
| 2026-04-10 | bugfix/2026-04-09-result-contract-hardening | release-candidate | Phase 2 COMPLETED handler metrics guard; gates green | PR #83, merge 663880e, `test_mission_result_fallback.py::TestCompletedHandlerMetricsGuard` (6 tests) |
| 2026-04-10 | bugfix/2026-04-09-session-status-normalization | release-candidate | Phase 4 `mark_idle()` wiring; gates green | PR #84, merge 10ded10, `test_session_status_restoration.py` (8 tests) |
| 2026-04-10 | test/2026-04-09-regression-net | release-candidate | Phase 5 regression sentinel; gates green | PR #85, merge 71543f9, `test_recovery_sentinel.py` (11 tests) |

---

## Rules for Updating This Ledger

1. Do not mark a phase `COMPLETE` until post-build audit is logged.
2. Do not replace evidence with narrative summaries.
3. If a phase is partially done, update the status and notes instead of pretending completion.
4. If the operator changes scope, record the change in notes.
5. If a PR is abandoned or superseded, preserve the record instead of deleting it.

---

## Minimum Evidence to Mark COMPLETE

A phase may be marked `COMPLETE` only if all of the following exist:

- approved packet id
- target branch
- changed files list
- tests run
- commit or PR reference
- post-build audit note
- acceptance criteria result

If one of these is missing, the phase should remain `BUILT_PENDING_AUDIT`, `IN_PROGRESS`, or `BLOCKED`.
