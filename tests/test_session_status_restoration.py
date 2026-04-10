"""
tests/test_session_status_restoration.py

ORCH-20260409-004 regression test (Phase 4 — Session Completion and
Status Normalization).

Verifies that after a WorkerSession headless send completes, the UI
status string does not retain stale "Requesting {provider}…" state.

Two cases:

1. **No loaded session** — `_finish_session_send()` runs with
   `self._svc.session_id` falsy.  Before the fix, the status stayed
   at "Requesting {provider}…" because nothing cleared it.  After the
   fix, `self._vm.mark_idle()` is called unconditionally, resetting
   the status to "Idle".

2. **Loaded session** — `on_session_loaded()` overwrites status to
   "Loaded: {name}  ({n} turns)" after mark_idle() runs, so the
   behavior is preserved.

These tests use direct `WorkbenchViewModel` interaction plus a
source-level regression to prevent accidental reversion.

Offline, deterministic, no live provider keys or Tk required.
"""
from __future__ import annotations

from core.types import ProviderName

# ── 1. Behavioral: ViewModel.mark_idle() clears stale request state ────


class TestMarkIdleClearsStaleRequestState:
    """Direct ViewModel interaction — no Tk, no workbench construction."""

    def _make_vm(self):  # type: ignore[no-untyped-def]
        """Build a ViewModel stand-in with just the fields we need.

        We don't import WorkbenchViewModel here to keep the test
        headless-friendly — mark_idle()'s contract is narrow enough
        that a minimal shim captures exactly what ui/app.py depends on.
        """
        class _VMShim:
            def __init__(self) -> None:
                self.request_in_flight = False
                self.stop_requested = False
                self.status = "Idle"

            def begin_request(self, provider: ProviderName) -> None:
                self.request_in_flight = True
                self.stop_requested = False
                self.status = f"Requesting {provider.value}…"

            def mark_idle(self) -> None:
                self.request_in_flight = False
                self.stop_requested = False
                if self.status.startswith("Requesting "):
                    self.status = "Idle"

        return _VMShim()

    def test_mark_idle_clears_requesting_status(self) -> None:
        """After begin_request, mark_idle must reset the stale string."""
        vm = self._make_vm()
        vm.begin_request(ProviderName.OPENAI)
        assert vm.status == "Requesting openai…"
        assert vm.request_in_flight is True

        vm.mark_idle()
        assert vm.status == "Idle"
        assert vm.request_in_flight is False
        assert vm.stop_requested is False

    def test_mark_idle_preserves_non_requesting_status(self) -> None:
        """mark_idle must not clobber other status strings."""
        vm = self._make_vm()
        vm.status = "Loaded: my_session  (5 turns)"
        vm.request_in_flight = True

        vm.mark_idle()
        assert vm.status == "Loaded: my_session  (5 turns)"
        assert vm.request_in_flight is False


# ── 2. Real ViewModel: ensure mark_idle() still behaves correctly ──────


class TestRealViewModelMarkIdle:
    """Use the real WorkbenchViewModel to guard against accidental
    changes to mark_idle() semantics that would break the Phase 4 fix."""

    def test_real_vm_mark_idle_clears_requesting(self) -> None:
        from core.types import ProgramSettings
        from services.viewmodel import WorkbenchViewModel

        vm = WorkbenchViewModel(config=ProgramSettings())
        vm.begin_request(ProviderName.OPENAI)
        assert vm.status.startswith("Requesting ")
        assert vm.request_in_flight is True

        vm.mark_idle()
        assert vm.status == "Idle"
        assert vm.request_in_flight is False
        assert vm.stop_requested is False

    def test_real_vm_mark_idle_preserves_other_status(self) -> None:
        from core.types import ProgramSettings
        from services.viewmodel import WorkbenchViewModel

        vm = WorkbenchViewModel(config=ProgramSettings())
        vm.status = "✓ openai — 42 tokens"
        vm.request_in_flight = True

        vm.mark_idle()
        assert vm.status == "✓ openai — 42 tokens"
        assert vm.request_in_flight is False


# ── 3. Source-level regression: _finish_session_send must call mark_idle ──


class TestFinishSessionSendSourceRegression:
    """The Phase 4 fix wires _vm.mark_idle() into _finish_session_send.
    Guard against accidental reversion via source-level check."""

    def test_finish_session_send_calls_mark_idle(self) -> None:
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()

        # Locate the _finish_session_send method
        finish_idx = src.find("def _finish_session_send(self)")
        assert finish_idx != -1, "_finish_session_send method not found"

        # Read the next ~2500 chars (the full method body)
        finish_body = src[finish_idx:finish_idx + 2500]

        # The body must call self._vm.mark_idle() unconditionally
        assert "self._vm.mark_idle()" in finish_body, (
            "_finish_session_send() must call self._vm.mark_idle() to clear "
            "stale 'Requesting {provider}…' status after completion "
            "(ORCH-20260409-004 Phase 4 fix)"
        )

    def test_finish_session_send_mark_idle_before_session_loaded(self) -> None:
        """mark_idle must run BEFORE on_session_loaded so the loaded-session
        path's status string ('Loaded: ...') wins cleanly."""
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()

        finish_idx = src.find("def _finish_session_send(self)")
        assert finish_idx != -1
        finish_body = src[finish_idx:finish_idx + 2500]

        # Match the actual call syntax (not string occurrences in comments).
        mark_idle_pos = finish_body.find("self._vm.mark_idle()")
        on_session_loaded_call_pos = finish_body.find(
            "self._vm.on_session_loaded(",
        )

        assert mark_idle_pos != -1, "self._vm.mark_idle() call missing"
        assert on_session_loaded_call_pos != -1, (
            "self._vm.on_session_loaded(...) call missing"
        )
        assert mark_idle_pos < on_session_loaded_call_pos, (
            "self._vm.mark_idle() must be called BEFORE "
            "self._vm.on_session_loaded() — otherwise mark_idle would "
            "reset the 'Loaded: ...' status set by on_session_loaded "
            "to 'Idle'"
        )


# ── 4. Phase 4 DoD acceptance ──────────────────────────────────────────


class TestPhase4DoD:
    """Phase 4 Definition of Done from packets/ORCH-20260409-004.md:
    - Completed runs do not leave stale requesting/busy status behind.
    - Loaded-session and no-session flows restore status deterministically.
    """

    def test_no_session_flow_lands_on_idle(self) -> None:
        """Simulated no-session completion must land on Idle, not Requesting."""
        from core.types import ProgramSettings
        from services.viewmodel import WorkbenchViewModel

        vm = WorkbenchViewModel(config=ProgramSettings())
        # Simulate start of request
        vm.begin_request(ProviderName.ANTHROPIC)
        assert vm.status == "Requesting anthropic…"

        # Simulate _finish_session_send() calling mark_idle() — the Phase
        # 4 fix — with no loaded session (sid is None, so on_session_loaded
        # does not run).
        vm.mark_idle()

        # Final status — no session loaded path
        final_status = vm.status
        assert final_status == "Idle", (
            f"No-session completion should land on 'Idle', got {final_status!r}"
        )
        assert not final_status.startswith("Requesting"), (
            "Phase 4 regression: stale 'Requesting' status leaked through"
        )

    def test_stop_requested_also_cleared(self) -> None:
        """mark_idle must also clear stop_requested (post-cancel cleanup)."""
        from core.types import ProgramSettings
        from services.viewmodel import WorkbenchViewModel

        vm = WorkbenchViewModel(config=ProgramSettings())
        vm.begin_request(ProviderName.OPENAI)
        vm.on_stop_requested()  # operator hit stop
        assert vm.stop_requested is True

        vm.mark_idle()
        assert vm.stop_requested is False
        assert vm.request_in_flight is False
