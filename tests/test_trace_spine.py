"""
tests/test_trace_spine.py
──────────────────────────
Regression tests for the observability trace spine.

Covers:
- bind_trace establishes context readable by current_trace()
- set_trace propagates context across simulated thread boundary
- trace_fields() returns expected keys
- TranscriptManager operations don't raise when trace context is active
"""
from __future__ import annotations

import threading
from unittest.mock import MagicMock

import pytest

from core.trace_context import (
    TraceContext,
    bind_trace,
    current_trace,
    reset_trace,
    set_trace,
    trace_fields,
)
from core.types import ProviderName
from services.transcript_manager import TranscriptManager


class TestBindTrace:
    """Verify bind_trace context manager establishes and restores context."""

    def test_bind_sets_fields(self) -> None:
        with bind_trace(session_id="s1", worker_id="w1", actor="operator") as ctx:
            assert ctx.session_id == "s1"
            assert ctx.worker_id == "w1"
            assert ctx.actor == "operator"
            assert len(ctx.correlation_id) == 12

    def test_bind_restores_on_exit(self) -> None:
        before = current_trace()
        with bind_trace(session_id="temp"):
            pass
        after = current_trace()
        assert before.correlation_id == after.correlation_id

    def test_current_trace_inside_bind(self) -> None:
        with bind_trace(session_id="abc"):
            ctx = current_trace()
            assert ctx.session_id == "abc"

    def test_nested_bind(self) -> None:
        with bind_trace(session_id="outer"):
            with bind_trace(session_id="inner"):
                assert current_trace().session_id == "inner"
            assert current_trace().session_id == "outer"


class TestSetTrace:
    """Verify set_trace/reset_trace for thread-boundary propagation."""

    def test_set_and_reset(self) -> None:
        ctx = TraceContext(session_id="thread-test", actor="worker")
        token = set_trace(ctx)
        assert current_trace().session_id == "thread-test"
        reset_trace(token)

    def test_thread_propagation(self) -> None:
        """Simulate the WorkerSession pattern: capture in parent, restore in child thread."""
        captured: list[TraceContext] = []

        with bind_trace(session_id="parent-session", actor="operator"):
            parent_ctx = current_trace()

            def child_thread() -> None:
                token = set_trace(parent_ctx)
                try:
                    captured.append(current_trace())
                finally:
                    reset_trace(token)

            t = threading.Thread(target=child_thread)
            t.start()
            t.join()

        assert len(captured) == 1
        assert captured[0].session_id == "parent-session"
        assert captured[0].actor == "operator"
        assert captured[0].correlation_id == parent_ctx.correlation_id


class TestTraceFields:
    """Verify trace_fields() returns expected keys."""

    def test_keys_present(self) -> None:
        fields = trace_fields()
        assert "correlation_id" in fields
        assert "session_id" in fields
        assert "worker_id" in fields
        assert "actor" in fields

    def test_fields_reflect_bind(self) -> None:
        with bind_trace(session_id="s1", worker_id="w1", actor="test"):
            fields = trace_fields()
            assert fields["session_id"] == "s1"
            assert fields["worker_id"] == "w1"
            assert fields["actor"] == "test"

    def test_default_actor(self) -> None:
        fields = trace_fields()
        assert fields["actor"] == "system"


class TestTranscriptManagerWithTrace:
    """Smoke test: TranscriptManager operations don't raise with active trace."""

    @pytest.fixture
    def mgr(self) -> TranscriptManager:
        svc = MagicMock()
        svc.get_transcript.return_value = []
        return TranscriptManager(svc)

    def test_begin_stream_with_trace(self, mgr: TranscriptManager) -> None:
        with bind_trace(session_id="smoke"):
            mgr.begin_stream(ProviderName.OPENAI)
            assert mgr.is_streaming

    def test_cancel_stream_with_trace(self, mgr: TranscriptManager) -> None:
        with bind_trace(session_id="smoke"):
            mgr.begin_stream(ProviderName.ANTHROPIC)
            mgr.cancel_stream()
            assert not mgr.is_streaming

    def test_get_renderable_turns_with_trace(self, mgr: TranscriptManager) -> None:
        with bind_trace(session_id="smoke"):
            turns = mgr.get_renderable_turns()
            assert isinstance(turns, list)


class TestWorkerTraceEnrichment:
    """Verify worker thread trace is enriched with worker_id."""

    def test_enriched_trace_includes_worker_id(self) -> None:
        """Simulate the WorkerSession pattern: caller trace enriched with worker_id."""
        from dataclasses import replace as _dc_replace

        with bind_trace(session_id="parent-session", actor="operator") as caller_ctx:
            enriched = _dc_replace(caller_ctx, worker_id="worker-abc123")
            token = set_trace(enriched)
            try:
                fields = trace_fields()
                assert fields["worker_id"] == "worker-abc123"
                assert fields["session_id"] == "parent-session"
                assert fields["actor"] == "operator"
                assert fields["correlation_id"] == caller_ctx.correlation_id
            finally:
                reset_trace(token)

    def test_enriched_trace_across_thread_boundary(self) -> None:
        """Full thread-boundary simulation with worker_id enrichment."""
        from dataclasses import replace as _dc_replace

        captured: list[dict[str, str | None]] = []

        with bind_trace(session_id="s1", actor="operator") as caller_ctx:
            enriched = _dc_replace(caller_ctx, worker_id="w42")

            def child() -> None:
                token = set_trace(enriched)
                try:
                    captured.append(trace_fields())
                finally:
                    reset_trace(token)

            t = threading.Thread(target=child)
            t.start()
            t.join()

        assert len(captured) == 1
        assert captured[0]["worker_id"] == "w42"
        assert captured[0]["session_id"] == "s1"

    def test_bind_trace_scope_covers_service_calls(self) -> None:
        """Verify trace stays active through the entire with block body."""
        result_inside: list[str | None] = []

        with bind_trace(session_id="scoped"):
            # Simulate service calls that run inside the with block
            result_inside.append(current_trace().session_id)
            result_inside.append(current_trace().session_id)

        assert result_inside == ["scoped", "scoped"]
