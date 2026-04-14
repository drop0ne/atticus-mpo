"""
tests/test_ui_wiring_audit.py

ORCH-20260411-013 regression test.

Verifies that every major operator-facing control in DualLLMWorkbench
maps to a live, authoritative backend path.  Proves:

1. No operator-visible send button routes through a dead or
   deprecated execution spine (LoopEngine was removed).
2. The Stop button correctly reflects WorkerSession state only.
3. Dead LoopEngine handler remnants are absent from the class.
4. All send/bridge controls converge on the unified startup seam
   established by Packet 012.

Offline, deterministic, no live provider keys required.
"""
from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

# ui.app requires tkinter; skip in headless CI.
pytest.importorskip("tkinter", reason="tkinter required for UI wiring audit tests")
from ui.app import DualLLMWorkbench

# ── Test 1: LoopEngine remnants fully removed ─────────────────────────


class TestLoopEngineRemoval:
    """Verify that all LoopEngine handler remnants are absent from the
    application class after the ORCH-20260411-013 audit."""

    _DEAD_ENGINE_METHODS = (
        "_engine_cancel_requested",
        "_on_engine_turn_start",
        "_on_engine_turn_complete",
        "_on_engine_turn_stream",
        "_engine_clear_streaming_preview",
        "_on_engine_turn_metrics",
        "_on_engine_halted",
    )

    def test_no_dead_engine_methods_on_class(self) -> None:
        """No dead LoopEngine callback method should exist on the class."""
        for method_name in self._DEAD_ENGINE_METHODS:
            assert not hasattr(DualLLMWorkbench, method_name), (
                f"Dead LoopEngine method {method_name!r} still exists on "
                f"DualLLMWorkbench — should have been removed by "
                f"ORCH-20260411-013"
            )

    def test_no_loop_engine_attribute_reference(self) -> None:
        """The source code must not reference _loop_engine as a live
        attribute (init assignment or conditional check)."""
        source_path = Path("ui/app.py")
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source)

        for node in ast.walk(tree):
            # Check for self._loop_engine = <non-None>
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Attribute)
                        and target.attr == "_loop_engine"
                        and not (
                            isinstance(node.value, ast.Constant)
                            and node.value.value is None
                        )
                    ):
                        pytest.fail(
                            f"Line {node.lineno}: self._loop_engine assigned "
                            f"a non-None value — LoopEngine should be fully "
                            f"removed"
                        )

    def test_loop_engine_not_imported(self) -> None:
        """LoopEngine class must not be imported into ui/app.py."""
        source_path = Path("ui/app.py")
        source = source_path.read_text(encoding="utf-8")
        # Check that 'LoopEngine' does not appear as an import name
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    assert alias.name != "LoopEngine", (
                        f"Line {node.lineno}: LoopEngine is still imported "
                        f"— should have been removed by ORCH-20260411-013"
                    )


# ── Test 2: Stop button wires to WorkerSession only ───────────────────


class TestStopButtonWiring:
    """The Stop button must only reference WorkerSession cancellation,
    not any deprecated LoopEngine path."""

    def test_stop_auto_source_has_no_loop_engine(self) -> None:
        """stop_auto() source must not reference _loop_engine."""
        source = inspect.getsource(DualLLMWorkbench.stop_auto)
        assert "_loop_engine" not in source, (
            "stop_auto() still references _loop_engine — "
            "should use WorkerSession only"
        )

    def test_stop_auto_cancels_active_session(self) -> None:
        """stop_auto() must call cancel_and_discard on active session."""
        source = inspect.getsource(DualLLMWorkbench.stop_auto)
        assert "cancel_and_discard" in source, (
            "stop_auto() does not call cancel_and_discard — "
            "WorkerSession cancellation missing"
        )


# ── Test 3: Send buttons converge on unified startup seam ─────────────


class TestSendButtonsConvergeOnUnifiedSeam:
    """All individual send buttons must route through
    _start_session_send, which delegates to _build_adapter and
    _launch_headless_session (Packet 012 authority seam)."""

    _SEND_METHODS = (
        "send_to_openai",
        "send_to_anthropic",
        "send_to_gemini",
        "send_to_ollama",
    )

    def test_all_send_methods_call_start_session_send(self) -> None:
        """Each send_to_* must delegate to _start_session_send."""
        for method_name in self._SEND_METHODS:
            method = getattr(DualLLMWorkbench, method_name)
            source = inspect.getsource(method)
            assert "_start_session_send" in source, (
                f"{method_name}() does not call _start_session_send — "
                f"bypasses unified startup seam"
            )

    def test_bridge_step_calls_start_session_send(self) -> None:
        """bridge_step must delegate to _start_session_send."""
        source = inspect.getsource(DualLLMWorkbench.bridge_step)
        assert "_start_session_send" in source

    def test_start_session_send_uses_build_adapter(self) -> None:
        """_start_session_send must delegate to _build_adapter."""
        source = inspect.getsource(DualLLMWorkbench._start_session_send)
        assert "_build_adapter" in source, (
            "_start_session_send does not use _build_adapter — "
            "adapter construction not unified"
        )

    def test_start_session_send_uses_launch_headless(self) -> None:
        """_start_session_send must delegate to _launch_headless_session."""
        source = inspect.getsource(DualLLMWorkbench._start_session_send)
        assert "_launch_headless_session" in source, (
            "_start_session_send does not use _launch_headless_session — "
            "session launch not unified"
        )

    def test_bridge_auto_uses_build_adapter(self) -> None:
        """bridge_auto (via _bridge_auto_inner) must use _build_adapter."""
        source = inspect.getsource(DualLLMWorkbench._bridge_auto_inner)
        assert "_build_adapter" in source, (
            "bridge_auto does not use _build_adapter — "
            "adapter construction not unified"
        )

    def test_bridge_auto_uses_launch_headless(self) -> None:
        """bridge_auto (via _bridge_auto_inner) must use _launch_headless_session."""
        source = inspect.getsource(DualLLMWorkbench._bridge_auto_inner)
        assert "_launch_headless_session" in source, (
            "bridge_auto does not use _launch_headless_session — "
            "session launch not unified"
        )


# ── Test 4: No send button bypasses WorkerSession ─────────────────────


class TestNoSendBypassesWorkerSession:
    """No operator-visible send control should construct a provider
    client directly — all must go through WorkerSession."""

    def test_no_direct_provider_call_in_send_methods(self) -> None:
        """send_to_* methods must not call provider .create() directly."""
        for method_name in (
            "send_to_openai",
            "send_to_anthropic",
            "send_to_gemini",
            "send_to_ollama",
            "bridge_step",
        ):
            source = inspect.getsource(getattr(DualLLMWorkbench, method_name))
            assert ".create(" not in source, (
                f"{method_name}() appears to call a provider .create() "
                f"directly — should use WorkerSession"
            )
            assert "chat.completions" not in source, (
                f"{method_name}() references chat.completions directly"
            )


# ── Test 5: Handler map coverage ──────────────────────────────────────


class TestHandlerMapCoverage:
    """Verify that critical methods expected by the control inventory
    exist on DualLLMWorkbench."""

    _EXPECTED_METHODS = (
        # Send/bridge
        "send_to_openai",
        "send_to_anthropic",
        "send_to_gemini",
        "send_to_ollama",
        "bridge_step",
        "bridge_auto",
        "stop_auto",
        # Unified startup seam (Packet 012)
        "_build_adapter",
        "_launch_headless_session",
        "_start_session_send",
        # Session management
        "_new_session",
        "_load_selected_session",
        # Polling and finish
        "_poll_active_session",
        "_finish_session_send",
        # Settings
        "_open_settings",
        # Transcript
        "_copy_transcript_markdown",
        "clear_transcript",
    )

    def test_all_expected_handler_methods_exist(self) -> None:
        """Every method in the handler map must exist on the class."""
        for method_name in self._EXPECTED_METHODS:
            assert hasattr(DualLLMWorkbench, method_name), (
                f"Expected handler method {method_name!r} missing from "
                f"DualLLMWorkbench"
            )
            assert callable(getattr(DualLLMWorkbench, method_name)), (
                f"{method_name!r} exists but is not callable"
            )
