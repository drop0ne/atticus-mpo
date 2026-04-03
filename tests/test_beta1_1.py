"""
tests/test_beta1_1.py
─────────────────────
v5.0.0-beta.1.1 P0 triage acceptance tests:
  P0-1 — Environment truthfulness
  P0-2 — OpenAI content corruption detection/sanitization
  P0-3 — Transcript truncation / incomplete turn integrity
  P0-4 — Verification hooks
"""
from __future__ import annotations

from pathlib import Path

import pytest

from core.env_diagnostics import get_env_report
from core.session_executor import SessionTurnResult
from core.types import APP_VERSION
from providers.openai_provider import _is_corrupted_content, _non_printable_ratio, _sanitize_content

# ─────────────────── P0-1: Environment Truthfulness ──────────────────────────


class TestEnvironmentTruthfulness:
    """Environment dialog must report truthful runtime identity."""

    def test_atticus_version_matches_canonical(self) -> None:
        report = get_env_report()
        assert report.atticus_version == APP_VERSION

    def test_python_executable_is_real(self) -> None:
        import sys
        report = get_env_report()
        assert report.python_executable == sys.executable

    def test_python_version_is_real(self) -> None:
        import sys
        report = get_env_report()
        assert report.python_version == sys.version

    def test_venv_detection_truthful(self) -> None:
        import sys
        report = get_env_report()
        in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
        assert report.is_venv == in_venv

    def test_runtime_provenance_contains_version(self) -> None:
        report = get_env_report()
        prov = report.runtime_provenance
        assert APP_VERSION in prov

    def test_runtime_provenance_contains_venv_status(self) -> None:
        report = get_env_report()
        prov = report.runtime_provenance
        assert "Venv:" in prov

    def test_envreport_is_frozen(self) -> None:
        report = get_env_report()
        with pytest.raises(AttributeError):
            report.atticus_version = "tampered"  # type: ignore[misc]


# ─────────────────── P0-2: Content Corruption Detection ──────────────────────


class TestContentCorruptionDetection:
    """Corrupted streaming content must be detected and sanitized."""

    def test_clean_content_not_corrupted(self) -> None:
        assert not _is_corrupted_content("Hello, this is a normal response.")

    def test_empty_content_not_corrupted(self) -> None:
        assert not _is_corrupted_content("")

    def test_content_with_newlines_not_corrupted(self) -> None:
        assert not _is_corrupted_content("Line 1\nLine 2\n\tIndented")

    def test_mostly_binary_is_corrupted(self) -> None:
        # 50% non-printable chars
        garbage = "hello\x00\x01\x02\x03\x04world"
        assert _is_corrupted_content(garbage)

    def test_high_control_chars_is_corrupted(self) -> None:
        text = "\x00" * 20 + "abc"
        assert _is_corrupted_content(text)

    def test_non_printable_ratio_zero_for_clean(self) -> None:
        assert _non_printable_ratio("Clean text") == 0.0

    def test_non_printable_ratio_for_mixed(self) -> None:
        # 5 chars clean + 5 control = 50%
        text = "abcde\x00\x01\x02\x03\x04"
        ratio = _non_printable_ratio(text)
        assert ratio == pytest.approx(0.5)

    def test_sanitize_removes_control_chars(self) -> None:
        text = "Hello\x00\x01 World\x02!"
        result = _sanitize_content(text)
        assert result == "Hello World!"

    def test_sanitize_preserves_whitespace(self) -> None:
        text = "Line 1\nLine 2\tTabbed"
        assert _sanitize_content(text) == text

    def test_sanitize_empty_returns_empty(self) -> None:
        assert _sanitize_content("") == ""

    def test_sanitize_all_garbage_returns_empty(self) -> None:
        assert _sanitize_content("\x00\x01\x02\x03") == ""


# ─────────────────── P0-3: Incomplete Turn Integrity ─────────────────────────


class TestIncompleteTurnIntegrity:
    """SessionTurnResult must carry finish_reason and complete status."""

    def test_complete_turn(self) -> None:
        result = SessionTurnResult(
            success=True, text="Full response", output_tokens=50,
            provider="openai", model_id="gpt-5.4",
            finish_reason="stop", complete=True,
        )
        assert result.complete is True
        assert result.finish_reason == "stop"

    def test_truncated_turn(self) -> None:
        result = SessionTurnResult(
            success=True, text="Partial respo", output_tokens=50,
            provider="openai", model_id="gpt-5.4",
            finish_reason="length", complete=False,
        )
        assert result.complete is False
        assert result.finish_reason == "length"

    def test_cancelled_turn(self) -> None:
        result = SessionTurnResult(
            success=False, text="Partial", output_tokens=10,
            provider="openai", model_id="gpt-5.4",
            cancelled=True, finish_reason=None, complete=False,
        )
        assert result.cancelled is True
        assert result.complete is False

    def test_default_complete_is_true(self) -> None:
        result = SessionTurnResult(success=True)
        assert result.complete is True
        assert result.finish_reason is None

    def test_frozen(self) -> None:
        result = SessionTurnResult(success=True)
        with pytest.raises(AttributeError):
            result.complete = False  # type: ignore[misc]


# ─────────────────── P0-4: Verification Hooks ────────────────────────────────


class TestVerificationHooks:
    """Verification scaffold must capture auditable snapshots."""

    def test_snapshot_captures_version(self, tmp_path: Path) -> None:
        from persistence.sqlite_store import SqliteStore
        from services.verification_hooks import capture_verification_snapshot

        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("verify-test")
            snapshot = capture_verification_snapshot(
                store=store, session_id=sid, label="test-run",
            )
            assert snapshot["app_version"] == APP_VERSION
            assert snapshot["label"] == "test-run"
            assert "python_executable" in snapshot
            assert "is_venv" in snapshot

    def test_snapshot_captures_turn_result(self, tmp_path: Path) -> None:
        from persistence.sqlite_store import SqliteStore
        from services.verification_hooks import capture_verification_snapshot

        result = SessionTurnResult(
            success=True, text="test output", output_tokens=42,
            input_tokens=100, provider="openai", model_id="gpt-5.4",
            finish_reason="stop", complete=True,
        )
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("verify-test")
            snapshot = capture_verification_snapshot(
                store=store, session_id=sid, turn_result=result,
            )
            assert snapshot["turn"]["provider"] == "openai"
            assert snapshot["turn"]["finish_reason"] == "stop"
            assert snapshot["turn"]["complete"] is True
            assert snapshot["turn"]["output_tokens"] == 42

    def test_snapshot_captures_session_cost(self, tmp_path: Path) -> None:
        from persistence.sqlite_store import SqliteStore
        from services.verification_hooks import capture_verification_snapshot

        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("cost-test")
            store.update_session_usage(
                sid, total_tokens=500, total_input_tokens=200,
                total_output_tokens=300, total_cost_usd=0.05,
            )
            snapshot = capture_verification_snapshot(store=store, session_id=sid)
            assert snapshot["session"]["total_cost_usd"] == pytest.approx(0.05)

    def test_checklist_is_nonempty(self) -> None:
        from services.verification_hooks import get_live_verification_checklist
        checklist = get_live_verification_checklist()
        assert len(checklist) >= 5
        assert any("Environment" in step or "environment" in step.lower() for step in checklist)

    def test_snapshot_without_turn_result(self, tmp_path: Path) -> None:
        from persistence.sqlite_store import SqliteStore
        from services.verification_hooks import capture_verification_snapshot

        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("no-turn")
            snapshot = capture_verification_snapshot(store=store, session_id=sid)
            assert "turn" not in snapshot


# ─────────────────── Version guard ───────────────────────────────────────────


class TestBeta11Version:
    def test_app_version(self) -> None:
        assert APP_VERSION.startswith("v5.0.0b")
