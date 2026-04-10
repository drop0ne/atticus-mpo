"""
tests/test_recovery_sentinel.py

ORCH-20260409-005 regression sentinel (Phase 5 — Regression Net).

This file is the single-source Phase 5 regression net.  It does NOT
duplicate the narrow tests in the per-phase files.  It provides three
complementary layers of protection:

1. **Coverage-map sentinel** — verifies that all six per-phase
   regression files exist with their expected minimum test counts.
   Fails if anyone accidentally deletes or empties a regression file.

2. **Source-level canary** — verifies that all five critical
   production code patterns from Phases 1-4 are still present in
   the source.  Fails if anyone reverts a fix without running the
   narrow per-phase regression.

3. **Cross-seam integration** — exercises Phase 2 (result contract
   metrics guard) + Phase 4 (mark_idle status restoration) in the
   same flow.  Catches regressions that only surface when repaired
   seams interact, which the narrow per-phase tests cannot see.

Offline, deterministic, no live provider keys or Tk required.
"""
from __future__ import annotations

import re
from pathlib import Path

from core.results import MissionResult
from core.types import ProviderName

# ── 1. Coverage-map sentinel ────────────────────────────────────────────


# Per-phase regression file manifest.  Each entry is:
#   (test_file, phase_label, min_expected_tests)
#
# Minimums are set below the current test count so that adding more
# tests never breaks the sentinel, but deletion/empty-ing fails loudly.
_PHASE_REGRESSION_MANIFEST: tuple[tuple[str, str, int], ...] = (
    ("tests/test_session_seed_speaker_fidelity.py",
     "Phase 1a — manual-send continuity seed", 4),
    ("tests/test_bridge_auto_seed_continuity.py",
     "Phase 1b — bridge_auto continuity seed", 3),
    ("tests/test_mission_result_fallback.py",
     "Phase 2 — result contract hardening", 20),
    ("tests/test_stream_epoch.py",
     "Phase 3a — stream epoch double-commit prevention", 10),
    ("tests/test_committed_boundary_mark.py",
     "Phase 3b — committed boundary mark (end-1c) invariant", 6),
    ("tests/test_session_status_restoration.py",
     "Phase 4 — session status normalization (mark_idle)", 6),
)


class TestRegressionCoverageMap:
    """Every repaired phase must have a corresponding regression file."""

    def test_all_phase_regression_files_exist(self) -> None:
        """Each phase regression file must be present on disk."""
        for path, label, _ in _PHASE_REGRESSION_MANIFEST:
            p = Path(path)
            assert p.exists(), (
                f"{label}: regression file missing: {path}"
            )
            assert p.is_file(), f"{label}: {path} is not a file"

    def test_all_phase_regression_files_have_minimum_test_count(self) -> None:
        """Each phase regression file must have at least the minimum
        expected number of test functions."""
        for path, label, min_count in _PHASE_REGRESSION_MANIFEST:
            p = Path(path)
            content = p.read_text(encoding="utf-8")
            test_count = len(re.findall(r"^\s*def test_\w+", content, re.MULTILINE))
            assert test_count >= min_count, (
                f"{label}: expected at least {min_count} test functions in "
                f"{path}, found {test_count}.  Did someone delete regression "
                f"coverage?"
            )

    def test_manifest_covers_expected_phases(self) -> None:
        """The manifest itself must not shrink below 6 phase entries."""
        assert len(_PHASE_REGRESSION_MANIFEST) >= 6, (
            "Recovery regression manifest must cover at least 6 phase "
            "regression files (Phase 1a, 1b, 2, 3a, 3b, 4)"
        )


# ── 2. Source-level canary ──────────────────────────────────────────────


# Production code invariants that must remain present.  Each entry is:
#   (source_file, required_pattern, phase_label)
_SOURCE_CANARIES: tuple[tuple[str, str, str], ...] = (
    # Phase 1a: manual-send continuity
    ("ui/app.py",
     "seed_turns = self._transcript_mgr.get_committed_typed_turns()",
     "Phase 1a: manual-send must build typed seed from TranscriptManager"),
    # Phase 1a/1b: WorkerSession.__init__ accepts seed_turns
    ("core/session.py",
     "seed_turns: tuple[Turn, ...] | None = None",
     "Phase 1: WorkerSession.__init__ must accept seed_turns kwarg"),
    # Phase 1: TranscriptManager exposes typed-read accessor
    ("services/transcript_manager.py",
     "def get_committed_typed_turns(self)",
     "Phase 1: TranscriptManager must expose get_committed_typed_turns()"),
    # Phase 1: session_turn_adapter has adapt_typed
    ("services/session_turn_adapter.py",
     "def adapt_typed(",
     "Phase 1: session_turn_adapter must expose adapt_typed()"),
    # Phase 1: session_turn_adapter _context_to_turns has lossy guard
    ("services/session_turn_adapter.py",
     "allow_lossy",
     "Phase 1: _context_to_turns() must have allow_lossy fail-loud guard"),
    # Phase 2: terminal fallback isinstance(_m, dict) guard
    ("ui/app.py",
     "isinstance(_m, dict)",
     "Phase 2: terminal fallback must guard metrics with isinstance(_m, dict)"),
    # Phase 2: terminal fallback anomaly warning log
    ("ui/app.py",
     "terminal-without-event anomaly",
     "Phase 2: terminal fallback must emit anomaly-level warning log"),
    # Phase 3a: TranscriptManager stream epoch counter
    ("services/transcript_manager.py",
     "_stream_epoch",
     "Phase 3a: TranscriptManager must have _stream_epoch counter"),
    # Phase 3a: stream_epoch property exposed
    ("services/transcript_manager.py",
     "def stream_epoch(self) -> int:",
     "Phase 3a: TranscriptManager must expose stream_epoch property"),
    # Phase 3b: committed_end_mark placement uses end-1c
    ("ui/app.py",
     'mark_set(self._committed_end_mark, "end-1c")',
     "Phase 3b: committed_end_mark must be placed at 'end-1c', not tk.END"),
    # Phase 4: mark_idle wiring in _finish_session_send
    ("ui/app.py",
     "self._vm.mark_idle()",
     "Phase 4: _finish_session_send must call self._vm.mark_idle()"),
    # Phase 1b: bridge_auto passes seed_turns
    ("ui/app.py",
     "seed_turns=seed_turns",
     "Phase 1b: bridge_auto must pass seed_turns= to WorkerSession/adapter"),
)


class TestSourceCanary:
    """Critical production code patterns that must remain present."""

    def test_all_source_canaries_present(self) -> None:
        """Every Phase 1-4 critical pattern must still be in the source."""
        missing: list[str] = []
        for source_file, pattern, label in _SOURCE_CANARIES:
            p = Path(source_file)
            if not p.exists():
                missing.append(f"{label}: source file missing {source_file}")
                continue
            content = p.read_text(encoding="utf-8")
            if pattern not in content:
                missing.append(f"{label}: pattern not found in {source_file}")
        assert not missing, (
            "Recovery source canary failed — one or more Phase 1-4 fixes "
            "have been reverted:\n  - " + "\n  - ".join(missing)
        )

    def test_no_context_to_turns_unguarded_call_in_adapter(self) -> None:
        """ProviderTurnAdapter.__call__ must not call _context_to_turns()
        without allow_lossy=True — bypassing the fail-loud guard would
        reintroduce the Phase 1 speaker-identity-collapse seam.

        Uses AST parsing so docstring/comment occurrences don't confuse
        the check — only real Call nodes are inspected.
        """
        import ast

        p = Path("services/session_turn_adapter.py")
        tree = ast.parse(p.read_text(encoding="utf-8"))

        unguarded: list[tuple[int, str]] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            # Match call to _context_to_turns (bare name)
            func = node.func
            if not isinstance(func, ast.Name):
                continue
            if func.id != "_context_to_turns":
                continue
            # Check for allow_lossy=True keyword
            has_allow_lossy = any(
                kw.arg == "allow_lossy"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is True
                for kw in node.keywords
            )
            if not has_allow_lossy:
                unguarded.append((node.lineno, ast.unparse(node)))

        assert not unguarded, (
            "Unguarded _context_to_turns() calls found in "
            "services/session_turn_adapter.py — all production calls "
            "on the continuity-critical path must either use "
            "adapt_typed() or pass allow_lossy=True:\n  - "
            + "\n  - ".join(f"line {ln}: {src}" for ln, src in unguarded)
        )


# ── 3. Cross-seam integration: Phase 2 + Phase 4 ────────────────────────


class TestPhase2And4Integration:
    """Cross-seam integration: a successful autonomous run must land on
    a deterministic Idle/Loaded status after the Phase 2 COMPLETED
    handler processes MissionResult.metrics (which may be None or
    sparse) and Phase 4's mark_idle() clears stale request state."""

    def _make_result(self, *, success: bool, metrics: object) -> MissionResult:
        """Build a MissionResult with explicit metrics control."""
        kwargs: dict[str, object] = {
            "session_id": "test-sess",
            "chunk_id": "test-chunk",
            "goal": "integration test",
            "final_state": "completed" if success else "failed",
            "success": success,
            "discarded": False,
            "metrics": metrics,
        }
        return MissionResult(**kwargs)  # type: ignore[arg-type]

    def _phase2_completed_handler_logic(
        self, result: MissionResult,
    ) -> tuple[int, int]:
        """Mirror the exact Phase 2 COMPLETED handler metrics extraction
        from ui/app.py _poll_active_session."""
        if result is not None and result.success:
            _m = result.metrics
            turns_completed = (
                _m.get("turns_completed", 0) if isinstance(_m, dict) else 0
            )
            total_out = (
                _m.get("output_tokens", 0) if isinstance(_m, dict) else 0
            )
            return (
                int(turns_completed) if isinstance(turns_completed, (int, float)) else 0,
                int(total_out) if isinstance(total_out, (int, float)) else 0,
            )
        return (0, 0)

    def test_successful_completion_with_none_metrics_then_mark_idle(self) -> None:
        """Successful autonomous run with metrics=None:
        1. Phase 2 guard extracts (0, 0) without crashing
        2. Phase 4 mark_idle clears stale 'Requesting' status
        3. Final state is deterministic Idle."""
        from core.types import ProgramSettings
        from services.viewmodel import WorkbenchViewModel

        # Simulate begin_request (ui/app.py _start_session_send / bridge_auto)
        vm = WorkbenchViewModel(config=ProgramSettings())
        vm.begin_request(ProviderName.ANTHROPIC)
        assert vm.status == "Requesting anthropic…"

        # Simulate COMPLETED handler with sparse metrics (Phase 2)
        result = self._make_result(success=True, metrics=None)
        turns_completed, total_out = self._phase2_completed_handler_logic(result)
        assert turns_completed == 0
        assert total_out == 0

        # Simulate _finish_session_send mark_idle (Phase 4)
        vm.mark_idle()

        # Final state must be Idle — no stale "Requesting anthropic…"
        assert vm.status == "Idle"
        assert vm.request_in_flight is False
        assert vm.stop_requested is False

    def test_successful_completion_with_rich_metrics_then_mark_idle(self) -> None:
        """Successful run with full metrics still lands on Idle correctly."""
        from core.types import ProgramSettings
        from services.viewmodel import WorkbenchViewModel

        vm = WorkbenchViewModel(config=ProgramSettings())
        vm.begin_request(ProviderName.OPENAI)

        result = self._make_result(
            success=True,
            metrics={"turns_completed": 5, "output_tokens": 1234},
        )
        turns_completed, total_out = self._phase2_completed_handler_logic(result)
        assert turns_completed == 5
        assert total_out == 1234

        vm.mark_idle()
        assert vm.status == "Idle"

    def test_successful_completion_with_non_dict_metrics_then_mark_idle(self) -> None:
        """Phase 2 isinstance guard + Phase 4 mark_idle together on
        type-violated metrics."""
        from core.types import ProgramSettings
        from services.viewmodel import WorkbenchViewModel

        vm = WorkbenchViewModel(config=ProgramSettings())
        vm.begin_request(ProviderName.GEMINI)

        # type: ignore — deliberately type-violated for the safety test
        result = self._make_result(success=True, metrics="not_a_dict")  # type: ignore[arg-type]
        turns_completed, total_out = self._phase2_completed_handler_logic(result)
        assert turns_completed == 0  # guard caught the non-dict
        assert total_out == 0

        vm.mark_idle()
        assert vm.status == "Idle"

    def test_failed_run_also_lands_on_deterministic_state(self) -> None:
        """Failed MissionResult: Phase 2 guard returns (0, 0), Phase 4
        mark_idle still clears stale state."""
        from core.types import ProgramSettings
        from services.viewmodel import WorkbenchViewModel

        vm = WorkbenchViewModel(config=ProgramSettings())
        vm.begin_request(ProviderName.OPENAI)
        vm.on_stop_requested()  # operator cancelled

        result = self._make_result(success=False, metrics=None)
        turns_completed, _ = self._phase2_completed_handler_logic(result)
        assert turns_completed == 0  # failed path skips metric extraction

        vm.mark_idle()
        # stop_requested must also be cleared by mark_idle
        assert vm.stop_requested is False
        assert vm.request_in_flight is False


# ── 4. Phase 5 DoD acceptance ──────────────────────────────────────────


class TestPhase5DoD:
    """Phase 5 Definition of Done from packets/ORCH-20260409-005.md:
    - Targeted regression coverage exists for each repaired phase
    - Tests fail when stale continuity/contract/render/status patterns
      are reintroduced
    - Net stays narrowly focused on repaired seams
    """

    def test_phase5_covers_all_repaired_phases(self) -> None:
        """Cross-check: every phase from 1a through 4 has both a
        dedicated regression file AND a source canary entry."""
        # Every manifest entry covers a phase
        phase_labels = {label.split("—")[0].strip() for _, label, _ in _PHASE_REGRESSION_MANIFEST}
        # Expected phase labels (from RECOVERY_PROGRAM.md)
        expected = {
            "Phase 1a",
            "Phase 1b",
            "Phase 2",
            "Phase 3a",
            "Phase 3b",
            "Phase 4",
        }
        assert phase_labels >= expected, (
            f"Missing phase coverage.  Expected: {expected}, "
            f"got: {phase_labels}"
        )

    def test_source_canary_covers_all_repaired_phases(self) -> None:
        """Every repaired phase has at least one source canary entry."""
        canary_phases: set[str] = set()
        for _, _, label in _SOURCE_CANARIES:
            # Extract "Phase NX" prefix
            match = re.match(r"Phase \d\w?", label)
            if match:
                canary_phases.add(match.group(0))
        # At least Phases 2, 3a, 3b, 4 must have source canary entries
        required_minimum = {"Phase 2", "Phase 3a", "Phase 3b", "Phase 4"}
        assert canary_phases >= required_minimum, (
            f"Source canary missing required phases.  Expected at least: "
            f"{required_minimum}, got: {canary_phases}"
        )


# ── 5. Phase 6 dead-code canary (architecture simplification) ──────────


# Symbols that MUST NOT reappear in ui/app.py.  These were removed as
# part of ORCH-20260409-006 (Phase 6: Architecture Simplification)
# because the legacy ConversationService-queue UI spine was confirmed
# to be self-referentially dead code — no send button or bridge entry
# point ever called into it.  All send/bridge routes now use
# WorkerSession exclusively.
_PHASE6_REMOVED_UI_SYMBOLS: tuple[str, ...] = (
    # Dead methods
    "def _start_turn(",
    "def _process_queue(",
    "def _handle_message(",
    "def _refresh_clipboard_text_cache(",
    "def _clipboard_text_snapshot(",
    # Dead attribute initializations
    "self._result_queue",
    "self._clipboard_text_cache",
    # Dead scheduling
    "self.after(_POLL_MS, self._process_queue)",
)

# Imports that MUST NOT reappear in ui/app.py unless a new valid caller
# is introduced.  These were removed because their only consumers were
# the dead queue spine.
_PHASE6_REMOVED_UI_IMPORTS: tuple[str, ...] = (
    "import queue",
    "RESULT_QUEUE_MAXSIZE",
    "resolve_prompt_config_for_request",
    "WorkerMessage",
    "StreamChunkMessage",
    "ResultMessage",
    "StreamDoneMessage",
    "ErrorMessage",
)


class TestPhase6DeadCodeCanary:
    """The legacy ConversationService-queue UI spine must stay deleted.

    Phase 6 Architecture Simplification (ORCH-20260409-006) removed
    self-referentially dead UI code.  This canary prevents accidental
    re-introduction of the spine during future refactors or merge
    conflicts.
    """

    def test_dead_ui_symbols_not_reintroduced(self) -> None:
        """No Phase 6-removed symbol may reappear in ui/app.py.

        Doc-string references are excluded via the skip rule below —
        only line-initial code references count.
        """
        src = Path("ui/app.py").read_text(encoding="utf-8")

        reintroduced: list[str] = []
        in_docstring = False
        docstring_delim = '"""'
        for line in src.splitlines():
            stripped = line.strip()
            # Track triple-quoted blocks
            if docstring_delim in stripped:
                # Count triple quotes on the line
                count = stripped.count(docstring_delim)
                if count == 1:
                    in_docstring = not in_docstring
                # count == 2 means single-line docstring, state unchanged
                continue
            if in_docstring:
                continue
            if stripped.startswith("#"):
                continue
            for symbol in _PHASE6_REMOVED_UI_SYMBOLS:
                if symbol in line:
                    reintroduced.append(f"  - {symbol!r} at line: {stripped[:80]}")

        assert not reintroduced, (
            "Phase 6 dead-code canary failed — one or more removed UI "
            "symbols have been reintroduced:\n" + "\n".join(reintroduced)
            + "\n\nThe Phase 6 simplification confirmed these symbols "
            "belong to a self-referentially dead queue spine.  If a new "
            "valid caller has been added, update this canary manifest."
        )

    def test_dead_ui_imports_not_reintroduced(self) -> None:
        """No Phase 6-removed import may reappear in ui/app.py."""
        src = Path("ui/app.py").read_text(encoding="utf-8")

        reintroduced: list[str] = []
        for line in src.splitlines():
            stripped = line.strip()
            if not stripped.startswith(("import ", "from ")):
                continue
            for symbol in _PHASE6_REMOVED_UI_IMPORTS:
                if symbol in stripped:
                    reintroduced.append(f"  - {symbol!r} in: {stripped}")

        assert not reintroduced, (
            "Phase 6 import canary failed — one or more removed imports "
            "have been reintroduced:\n" + "\n".join(reintroduced)
        )

    def test_canonical_send_spine_is_worker_session(self) -> None:
        """The canonical send path must remain WorkerSession — not the
        removed ConversationService-queue path."""
        src = Path("ui/app.py").read_text(encoding="utf-8")

        # Every production send method must route via WorkerSession
        # (either directly or via _start_session_send which does).
        assert "def _start_session_send(" in src, (
            "_start_session_send (the canonical send path) is missing"
        )
        assert "WorkerSession(" in src, (
            "WorkerSession construction is missing from ui/app.py"
        )
        # bridge_auto must exist and use WorkerSession
        assert "def bridge_auto(" in src
        # bridge_step should delegate to _start_session_send
        assert "def bridge_step(" in src
