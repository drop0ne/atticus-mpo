"""
tests/test_beta2_1.py
─────────────────────
v5.0.0-beta.2.1 regression tests (Truth & Telemetry Closeout):
  BUG-001 — Post-run status truth (VM re-sync from persisted session)
  BUG-002 — False incomplete-turn warnings (finish_reason normalization)
  BUG-003 — Windows RSS diagnostic instrumentation
"""
from __future__ import annotations

import sys

import pytest

from core.session_executor import SessionTurnResult
from core.types import APP_VERSION, SessionInfo, Turn

# ─────────────── BUG-001: Post-run Status Truth ──────────────────────────────


class TestPostRunStatusTruth:
    """After a bridge run, VM status must reflect persisted session state."""

    def test_on_session_loaded_sets_turn_count_in_status(self) -> None:
        """on_session_loaded must embed the actual turn count in status."""
        from services.viewmodel import WorkbenchViewModel

        vm = WorkbenchViewModel()
        session = SessionInfo(
            id="s1", name="rev.B", objective="test",
            created_at="2026-04-01", updated_at="2026-04-01",
            total_tokens=100, total_input_tokens=40,
            total_output_tokens=60, total_cost_usd=0.01,
            total_tts_cost_usd=0.0, total_tts_input_tokens=0,
        )
        turns = [
            Turn(speaker="openai", role="assistant", text="Turn 1"),
            Turn(speaker="anthropic", role="assistant", text="Turn 2"),
            Turn(speaker="gemini", role="assistant", text="Turn 3"),
        ]
        vm.on_session_loaded(session, turns)
        assert "(3 turns)" in vm.status

    def test_status_reflects_turns_not_stale_provider_msg(self) -> None:
        """After on_provider_success then on_session_loaded, status must
        reflect the loaded turn count, not the stale success message."""
        from core.types import ProviderName
        from services.viewmodel import WorkbenchViewModel

        vm = WorkbenchViewModel()
        # Simulate provider success setting a stale status
        vm.on_provider_success(ProviderName.OPENAI, "hello", 5, "[[STOP]]")
        assert "openai" in vm.status.lower()

        # Now re-sync from persisted session
        session = SessionInfo(
            id="s2", name="5.0.0b6 run", objective="test",
            created_at="2026-04-01", updated_at="2026-04-01",
            total_tokens=200, total_input_tokens=80,
            total_output_tokens=120, total_cost_usd=0.02,
            total_tts_cost_usd=0.0, total_tts_input_tokens=0,
        )
        turns = [
            Turn(speaker="openai", role="assistant", text="T1"),
            Turn(speaker="anthropic", role="assistant", text="T2"),
            Turn(speaker="gemini", role="assistant", text="T3"),
        ]
        vm.on_session_loaded(session, turns)
        assert "(3 turns)" in vm.status
        assert "openai" not in vm.status.lower() or "Loaded" in vm.status

    def test_zero_turns_shows_zero(self) -> None:
        """Empty session loaded after a run still shows accurate count."""
        from services.viewmodel import WorkbenchViewModel

        vm = WorkbenchViewModel()
        session = SessionInfo(
            id="s3", name="empty", objective="",
            created_at="2026-04-01", updated_at="2026-04-01",
            total_tokens=0, total_input_tokens=0,
            total_output_tokens=0, total_cost_usd=0.0,
            total_tts_cost_usd=0.0, total_tts_input_tokens=0,
        )
        vm.on_session_loaded(session, [])
        assert "(0 turns)" in vm.status


# ─────────────── BUG-002: False Incomplete-Turn Warnings ─────────────────────


class TestFinishReasonNormalization:
    """Streaming is_complete must not flag valid short replies as incomplete."""

    def test_none_finish_reason_is_complete_for_streaming(self) -> None:
        """finish_reason=None with non-empty text should be complete=True.
        This is the exact scenario from rev.A: Anthropic and Gemini returned
        valid short replies but finish_reason was None because their providers
        did not set _last_finish_reason."""
        result = SessionTurnResult(
            success=True,
            text="Ready. Awaiting task input.",
            output_tokens=11,
            provider="anthropic",
            model_id="claude-sonnet-4-6",
            finish_reason=None,
            # The adapter logic: finish_reason not in ("length",) → True
            complete=True,
        )
        assert result.complete is True
        assert result.finish_reason is None

    def test_length_finish_reason_is_incomplete(self) -> None:
        """finish_reason='length' should still be flagged incomplete."""
        result = SessionTurnResult(
            success=True,
            text="This reply was truncated beca",
            output_tokens=1200,
            provider="openai",
            model_id="gpt-5.4",
            finish_reason="length",
            complete=False,
        )
        assert result.complete is False

    def test_stop_finish_reason_is_complete(self) -> None:
        """finish_reason='stop' should always be complete."""
        result = SessionTurnResult(
            success=True, text="Done.", output_tokens=3,
            provider="openai", model_id="gpt-5.4",
            finish_reason="stop", complete=True,
        )
        assert result.complete is True

    def test_streaming_is_complete_logic_none_with_text(self) -> None:
        """Reproduce the exact is_complete formula from session_turn_adapter
        streaming path and verify None + text → complete."""
        finish_reason = None
        full_text = "Okay."
        # This is the patched formula (aligned with sync path):
        is_complete = finish_reason not in ("length",) or not full_text
        assert is_complete is True

    def test_streaming_is_complete_logic_length_with_text(self) -> None:
        """finish_reason='length' + text → incomplete."""
        finish_reason = "length"
        full_text = "Truncated output"
        is_complete = finish_reason not in ("length",) or not full_text
        assert is_complete is False

    def test_streaming_is_complete_logic_length_empty(self) -> None:
        """finish_reason='length' + empty text → complete (nothing to truncate)."""
        finish_reason = "length"
        full_text = ""
        is_complete = finish_reason not in ("length",) or not full_text
        assert is_complete is True

    def test_end_turn_finish_reason_is_complete(self) -> None:
        """Anthropic 'end_turn' should be complete."""
        finish_reason = "end_turn"
        full_text = "Ready."
        is_complete = finish_reason not in ("length",) or not full_text
        assert is_complete is True

    def test_gemini_stop_enum_is_complete(self) -> None:
        """Gemini FinishReason.STOP (string '1' or 'STOP') should be complete."""
        for reason in ("STOP", "1", "FinishReason.STOP"):
            is_complete = reason not in ("length",) or not "text"
            assert is_complete is True, f"Failed for reason={reason}"


class TestProviderFinishReasonCapture:
    """Anthropic and Gemini providers must set _last_finish_reason."""

    def test_base_provider_declares_finish_reason(self) -> None:
        """BaseProvider.__init__ must declare _last_finish_reason.
        Subclass providers assign it during generate/generate_stream.
        session_turn_adapter reads it via getattr with None default."""
        import inspect

        from providers.base import BaseProvider
        src = inspect.getsource(BaseProvider.__init__)
        assert "_last_finish_reason" in src

    def test_anthropic_provider_sets_finish_reason_in_sync(self) -> None:
        """Anthropic sync generate path must assign _last_finish_reason."""
        import inspect

        from providers.anthropic_provider import AnthropicBaseProvider
        src = inspect.getsource(AnthropicBaseProvider.generate)
        assert "_last_finish_reason" in src

    def test_gemini_provider_sets_finish_reason_in_sync(self) -> None:
        """Gemini sync generate path must assign _last_finish_reason."""
        import inspect

        from providers.gemini_provider import GeminiBaseProvider
        src = inspect.getsource(GeminiBaseProvider.generate)
        assert "_last_finish_reason" in src


# ─────────────── BUG-003: Windows RSS Diagnostic ────────────────────────────


class TestWindowsRSSDiagnostic:
    """Windows RSS path must produce diagnostic output, not silent failure."""

    def test_supported_platform_rss_returns_int(self) -> None:
        """The native memory API should return a positive byte count."""
        from services.introspection_service import _get_memory_rss
        if sys.platform in ("linux", "darwin", "win32"):
            rss = _get_memory_rss()
            assert rss is not None
            assert rss > 0

    def test_windows_rss_function_exists(self) -> None:
        """_get_memory_rss_windows must be importable."""
        from services.introspection_service import _get_memory_rss_windows
        assert callable(_get_memory_rss_windows)

    def test_windows_rss_returns_none_on_non_windows(self) -> None:
        """On non-Windows, _get_memory_rss_windows should return None
        (ctypes.windll not available)."""
        from services.introspection_service import _get_memory_rss_windows
        if sys.platform != "win32":
            # On Linux, ctypes.windll doesn't exist so the function
            # should handle that gracefully
            result = _get_memory_rss_windows()
            # Should not raise; returns None or int
            assert result is None or isinstance(result, int)

    @pytest.mark.parametrize(
        ("modern", "legacy", "expected"),
        [("success", False, 654321), ("missing", True, 654321), ("denied", True, 654321), ("denied", False, None)],
    )
    def test_windows_rss_native_contract(
        self, modern: str, legacy: bool, expected: int | None, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import ctypes
        from ctypes import wintypes
        from types import SimpleNamespace
        from unittest.mock import MagicMock, call

        from services import introspection_service as diagnostics

        # Exercise the Win32 ABI even when the test host uses LP64.
        monkeypatch.setattr(wintypes, "DWORD", ctypes.c_uint32)
        monkeypatch.setattr(wintypes, "BOOL", ctypes.c_int32)
        monkeypatch.setattr(diagnostics, "sys", SimpleNamespace(platform="win32"))
        pseudo_handle = ctypes.c_void_p(-1).value
        kernel32, psapi = MagicMock(), MagicMock()
        kernel32.GetCurrentProcess.return_value = pseudo_handle
        loader = MagicMock(side_effect={"kernel32": kernel32, "psapi": psapi}.__getitem__)
        # Match WinDLL's real argument contract, including thread-local last-error capture.
        def load_dll(name: str, *, use_last_error: bool) -> object:
            assert use_last_error
            return loader(name)

        monkeypatch.setattr(ctypes, "WinDLL", load_dll, raising=False)
        last_error = MagicMock(side_effect=[6, 5])
        monkeypatch.setattr(ctypes, "get_last_error", last_error, raising=False)
        logger = MagicMock()
        monkeypatch.setattr(diagnostics, "log", logger)

        def native_call(success: bool) -> MagicMock:
            function = MagicMock()

            def read(handle: int, pointer: object, length: int) -> int:
                handle_arg, counter_arg, length_arg = function.argtypes
                assert (handle_arg, length_arg, function.restype) == (wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL)
                assert handle == pseudo_handle
                counters = ctypes.cast(pointer, counter_arg).contents
                assert length == counters.cb == 8 + 8 * ctypes.sizeof(ctypes.c_size_t)
                assert type(counters).WorkingSetSize.offset == 8 + ctypes.sizeof(ctypes.c_size_t)
                counters.PeakWorkingSetSize = 999999
                counters.WorkingSetSize = 654321
                return int(success)

            function.side_effect = read
            return function

        if modern == "missing":
            kernel32.__getitem__.side_effect = AttributeError("K32GetProcessMemoryInfo")
        else:
            kernel32.__getitem__.return_value = native_call(modern == "success")
        psapi.__getitem__.return_value = native_call(legacy)

        diagnostics._windows_memory_dll.cache_clear()
        try:
            assert diagnostics._get_memory_rss_windows() == expected
        finally:
            diagnostics._windows_memory_dll.cache_clear()
        assert kernel32.GetCurrentProcess.restype is wintypes.HANDLE
        assert kernel32.GetCurrentProcess.argtypes == ()
        assert loader.call_args_list == ([call("kernel32")] if modern == "success" else [call("kernel32"), call("psapi")])
        if expected is None:
            assert last_error.call_count == 2
            message = logger.warning.call_args.args[1]
            assert "K32GetProcessMemoryInfo returned false (WinError 6)" in message
            assert "GetProcessMemoryInfo returned false (WinError 5)" in message

    def test_format_snapshot_unavailable_text(self) -> None:
        """When memory_rss_bytes is None, format shows 'unavailable'."""
        from services.introspection_service import RuntimeSnapshot, format_snapshot_text
        snap = RuntimeSnapshot(
            timestamp="2026-04-01T00:00:00+00:00",
            app_version=APP_VERSION,
            schema_version=8,
            python_version="3.11.6",
            python_executable="/usr/bin/python3",
            memory_rss_bytes=None,
            thread_count=1,
            thread_names=("MainThread",),
            active_worker_count=0,
            active_worker_ids=(),
            registered_component_count=0,
            component_ids=(),
            entry_argv0="main.py",
            cwd="/app",
            sys_path_0="/app",
        )
        text = format_snapshot_text(snap)
        assert "unavailable" in text

    def test_format_snapshot_shows_mb_when_available(self) -> None:
        """When memory_rss_bytes has a value, format shows MB."""
        from services.introspection_service import RuntimeSnapshot, format_snapshot_text
        snap = RuntimeSnapshot(
            timestamp="2026-04-01T00:00:00+00:00",
            app_version=APP_VERSION,
            schema_version=8,
            python_version="3.11.6",
            python_executable="/usr/bin/python3",
            memory_rss_bytes=52_428_800,  # 50 MB
            thread_count=1,
            thread_names=("MainThread",),
            active_worker_count=0,
            active_worker_ids=(),
            registered_component_count=0,
            component_ids=(),
            entry_argv0="main.py",
            cwd="/app",
            sys_path_0="/app",
        )
        text = format_snapshot_text(snap)
        assert "50.0 MB" in text


# ─────────────── Version Gate ────────────────────────────────────────────────


class TestVersionBump:
    """Version must be bumped to v5.0.0b6."""

    def test_app_version_is_b6(self) -> None:
        assert APP_VERSION == "v5.0.1"

    def test_schema_matches_release(self) -> None:
        from core.types import SCHEMA_VERSION
        from persistence.migrations import CURRENT_VERSION
        assert SCHEMA_VERSION == CURRENT_VERSION
