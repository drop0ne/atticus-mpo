"""
tests/test_mission_result_fallback.py

Regression tests for the P0 fix: terminal-without-event fallback in
_poll_active_session() must use MissionResult fields — not the
nonexistent SessionTurnResult attributes (provider/model_id/text/error).
"""
from __future__ import annotations

from core.results import MissionResult

_SENTINEL = object()


def _make_result(
    *,
    success: bool = True,
    discarded: bool = False,
    final_state: str = "completed",
    report: object = _SENTINEL,
    errors: object = _SENTINEL,
    metrics: object = _SENTINEL,
) -> MissionResult:
    """Build a MissionResult with explicit control over None/missing fields.

    Uses a sentinel so callers can pass report=None, metrics=None, or
    errors=None to exercise the absolute-minimum edge case.
    """
    kwargs: dict[str, object] = {
        "session_id": "test-sess",
        "chunk_id": "test-chunk",
        "goal": "test goal",
        "final_state": final_state,
        "success": success,
        "discarded": discarded,
    }
    if report is not _SENTINEL:
        kwargs["report"] = report
    if errors is not _SENTINEL:
        kwargs["errors"] = errors
    if metrics is not _SENTINEL:
        kwargs["metrics"] = metrics
    else:
        kwargs["metrics"] = {}
    return MissionResult(**kwargs)  # type: ignore[arg-type]


# ── 1. Attribute contract: MissionResult must NOT have STR attributes ──────


class TestMissionResultContract:
    """MissionResult must not have SessionTurnResult-style attributes."""

    def test_no_provider_attribute(self) -> None:
        r = _make_result()
        assert not hasattr(r, "provider")

    def test_no_model_id_attribute(self) -> None:
        r = _make_result()
        assert not hasattr(r, "model_id")

    def test_no_text_attribute(self) -> None:
        r = _make_result()
        assert not hasattr(r, "text")

    def test_no_error_attribute(self) -> None:
        r = _make_result()
        assert not hasattr(r, "error")

    def test_no_finish_reason_attribute(self) -> None:
        r = _make_result()
        assert not hasattr(r, "finish_reason")


# ── 2. Source-level regression: app.py must not dereference old attrs ──────


class TestFallbackSourceRegression:
    """The terminal-without-event branch must use MissionResult fields."""

    def test_no_result_dot_provider(self) -> None:
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert "result.provider" not in src

    def test_no_result_dot_model_id(self) -> None:
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert "result.model_id" not in src

    def test_no_result_dot_text(self) -> None:
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert "result.text" not in src

    def test_no_result_dot_error_bare(self) -> None:
        """result.error must not appear — use result.errors (tuple)."""
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        # result.errors is fine; result.error is the crash
        for line in src.splitlines():
            if "result.error" in line and "result.errors" not in line:
                raise AssertionError(f"Found bare result.error: {line.strip()}")

    def test_uses_result_report(self) -> None:
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert "result.report" in src

    def test_uses_result_final_state(self) -> None:
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert "result.final_state" in src

    def test_uses_guarded_metrics_access(self) -> None:
        """Metrics access must be guarded with isinstance(dict) check."""
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert "isinstance(_m, dict)" in src
        assert '_m.get("provider"' in src
        assert '_m.get("model_id"' in src


# ── 3. Behavioral: safe handling of sparse MissionResult objects ───────────


class TestSparseMissionResultHandling:
    """Attribute mapping must not crash on sparse/missing metrics."""

    def test_completed_with_sparse_metrics(self) -> None:
        """Completed result with no provider/model in metrics."""
        r = _make_result(success=True, report="Some output")
        provider = str(r.metrics.get("provider", "unknown"))
        model = str(r.metrics.get("model_id", "unknown"))
        errors = "; ".join(r.errors) if r.errors else ""
        assert provider == "unknown"
        assert model == "unknown"
        assert errors == ""
        assert len(r.report) == 11

    def test_failed_with_errors(self) -> None:
        """Failed result with error tuple."""
        r = _make_result(
            success=False,
            final_state="failed",
            errors=("Timeout after 360s", "Connection refused"),
        )
        errors = "; ".join(r.errors) if r.errors else ""
        assert "Timeout" in errors
        assert "Connection refused" in errors
        assert r.final_state == "failed"

    def test_discarded_no_metadata(self) -> None:
        """Discarded result with no provider/model metrics."""
        r = _make_result(discarded=True, final_state="discarded")
        provider = str(r.metrics.get("provider", "unknown"))
        assert provider == "unknown"
        assert r.report == ""
        assert len(r.report) == 0

    def test_top_level_exception_no_metrics(self) -> None:
        """Top-level exception result — empty metrics dict."""
        r = _make_result(
            success=False,
            final_state="failed",
            errors=("RuntimeError: unexpected",),
            metrics={},
        )
        provider = str(r.metrics.get("provider", "unknown"))
        model = str(r.metrics.get("model_id", "unknown"))
        errors = "; ".join(r.errors)
        assert provider == "unknown"
        assert model == "unknown"
        assert "RuntimeError" in errors

    def test_rich_metrics_preserved(self) -> None:
        """Result with full metrics — values should come through."""
        r = _make_result(
            success=True,
            report="Full response text",
            metrics={"provider": "ollama", "model_id": "gemma3:27b", "turns_completed": 3},
        )
        assert str(r.metrics.get("provider", "unknown")) == "ollama"
        assert str(r.metrics.get("model_id", "unknown")) == "gemma3:27b"
        assert r.final_state == "completed"


# ── 4. Defense-in-depth: None/malformed payload safety ─────────────────


class TestMalformedPayloadSafety:
    """The fallback mapping must survive None/malformed values without raising."""

    def _run_mapping(self, result: MissionResult) -> dict[str, str]:
        """Execute the exact attribute mapping from the fallback path.

        Mirrors the code in _poll_active_session terminal-without-event
        branch exactly.  Any TypeError/AttributeError here would crash
        the Tkinter after() callback in production.
        """
        _m = result.metrics
        _provider = (
            str(_m.get("provider", "unknown"))
            if isinstance(_m, dict) else "unknown"
        )
        _model = (
            str(_m.get("model_id", "unknown"))
            if isinstance(_m, dict) else "unknown"
        )
        _report = result.report or ""
        _errors = "; ".join(result.errors) if result.errors else ""
        return {
            "provider": _provider,
            "model": _model,
            "report": _report,
            "errors": _errors,
            "text_len": str(len(_report)),
            "final_state": result.final_state,
        }

    def test_report_none_and_metrics_none(self) -> None:
        """MANDATORY: report=None and metrics=None simultaneously."""
        r = _make_result(report=None, metrics=None)
        m = self._run_mapping(r)
        assert m["provider"] == "unknown"
        assert m["model"] == "unknown"
        assert m["report"] == ""
        assert m["text_len"] == "0"

    def test_metrics_none(self) -> None:
        r = _make_result(metrics=None, report="some text")
        m = self._run_mapping(r)
        assert m["provider"] == "unknown"
        assert m["model"] == "unknown"
        assert m["text_len"] == "9"

    def test_report_none(self) -> None:
        r = _make_result(report=None)
        m = self._run_mapping(r)
        assert m["report"] == ""
        assert m["text_len"] == "0"

    def test_errors_none(self) -> None:
        r = _make_result(errors=None)
        m = self._run_mapping(r)
        assert m["errors"] == ""

    def test_all_none_simultaneously(self) -> None:
        """Absolute minimum object: every optional field is None/empty."""
        r = _make_result(report=None, metrics=None, errors=None)
        m = self._run_mapping(r)
        assert m["provider"] == "unknown"
        assert m["model"] == "unknown"
        assert m["report"] == ""
        assert m["errors"] == ""
        assert m["text_len"] == "0"
        assert m["final_state"] == "completed"

    def test_metrics_non_dict(self) -> None:
        """metrics is a non-dict type — must not crash."""
        r = _make_result(metrics="not_a_dict")  # type: ignore[arg-type]
        m = self._run_mapping(r)
        assert m["provider"] == "unknown"
        assert m["model"] == "unknown"

    def test_anomaly_warning_in_source(self) -> None:
        """Fallback path must emit warning-level anomaly log."""
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        assert "terminal-without-event anomaly" in src
        assert "log.warning" in src


# ── 5. COMPLETED handler: result.metrics guarded (ORCH-20260409-002) ────


class TestCompletedHandlerMetricsGuard:
    """The _poll_active_session COMPLETED handler must guard
    result.metrics before calling .get() — the field is annotated
    dict[str, object] but accepts None at runtime.  An unguarded .get()
    turns a successful autonomous run into a terminal crash."""

    def _run_completed_mapping(self, result: MissionResult) -> dict[str, int]:
        """Mirror the exact logic of the COMPLETED handler at ui/app.py:1646+.

        This is the code that crashes on parent commit (before Phase 2
        completion) when result.metrics is None.
        """
        if result is not None and result.success:
            _m = result.metrics
            turns_completed = (
                _m.get("turns_completed", 0) if isinstance(_m, dict) else 0
            )
            total_out = (
                _m.get("output_tokens", 0) if isinstance(_m, dict) else 0
            )
            return {
                "turns_completed": int(turns_completed) if isinstance(turns_completed, (int, float)) else 0,
                "output_tokens": int(total_out) if isinstance(total_out, (int, float)) else 0,
            }
        return {"turns_completed": 0, "output_tokens": 0}

    def test_completed_with_none_metrics(self) -> None:
        """Mandatory: successful MissionResult with metrics=None.

        On parent commit this would raise AttributeError on None.get().
        """
        r = _make_result(success=True, metrics=None)
        m = self._run_completed_mapping(r)
        assert m["turns_completed"] == 0
        assert m["output_tokens"] == 0

    def test_completed_with_sparse_metrics(self) -> None:
        """Successful MissionResult with empty dict metrics."""
        r = _make_result(success=True, metrics={})
        m = self._run_completed_mapping(r)
        assert m["turns_completed"] == 0
        assert m["output_tokens"] == 0

    def test_completed_with_rich_metrics(self) -> None:
        """Metrics with turns_completed and output_tokens are honored."""
        r = _make_result(
            success=True,
            metrics={"turns_completed": 5, "output_tokens": 1234},
        )
        m = self._run_completed_mapping(r)
        assert m["turns_completed"] == 5
        assert m["output_tokens"] == 1234

    def test_completed_with_non_dict_metrics(self) -> None:
        """Non-dict metrics (type violation) must not crash."""
        r = _make_result(success=True, metrics="not_a_dict")  # type: ignore[arg-type]
        m = self._run_completed_mapping(r)
        assert m["turns_completed"] == 0
        assert m["output_tokens"] == 0

    def test_unsuccessful_result_skips_mapping(self) -> None:
        """Failed results don't enter the log branch regardless of metrics."""
        r = _make_result(success=False, metrics=None)
        m = self._run_completed_mapping(r)
        assert m["turns_completed"] == 0
        assert m["output_tokens"] == 0

    def test_completed_handler_source_uses_isinstance_guard(self) -> None:
        """The COMPLETED handler in ui/app.py must use isinstance(_m, dict).

        Source-level regression: prevents accidental reversion to the
        bare `result.metrics.get(...)` pattern that caused the crash.
        """
        with open("ui/app.py", encoding="utf-8") as f:
            src = f.read()
        # Locate the COMPLETED handler block
        completed_idx = src.find("elif etype == COMPLETED:")
        assert completed_idx != -1, "COMPLETED handler not found in ui/app.py"
        # Read ~30 lines forward and verify the guard pattern is present
        completed_block = src[completed_idx:completed_idx + 2000]
        assert "isinstance(_m, dict)" in completed_block, (
            "COMPLETED handler must guard metrics with isinstance(_m, dict) "
            "— bare result.metrics.get(...) can crash on None metrics"
        )
        # Verify the bare pattern is absent in this block
        assert 'result.metrics.get("turns_completed"' not in completed_block, (
            "COMPLETED handler still uses bare result.metrics.get() — "
            "this is the Phase 2 gap that ORCH-20260409-002 must close"
        )
