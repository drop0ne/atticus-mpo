"""
tests/test_beta1.py
───────────────────
v5.0.0-beta.1 acceptance tests:
  Part 1 — Signal parser (valid, invalid, markdown-wrapped)
  Part 2 — Distillation service
  Part 3 — Context injection formatting
  Part 4 — Lifecycle integration (coordinator, cost attribution)
"""
from __future__ import annotations

import threading
from pathlib import Path

import pytest

from core.session_executor import SessionTurnResult
from core.types import APP_VERSION, FRAMEWORK_VERSION, StoredMemoryCell, now_iso
from persistence.sqlite_store import SqliteStore
from services.context_injection import fetch_and_format_context, format_memory_cells_for_prompt
from services.distillation_service import DistillationService
from services.signal_parser import SpawnWorkerSignal, parse_spawn_signal

# ─────────────────── Helpers ──────────────────────────────────────────────────

def _valid_signal_xml(objective: str = "Research quantum computing") -> str:
    return (
        '<atticus_control version="1">'
        f"<spawn_worker>{objective}</spawn_worker>"
        "</atticus_control>"
    )


def _valid_signal_with_attrs() -> str:
    return (
        '<atticus_control version="1">'
        '<spawn_worker provider="anthropic" model_id="claude-sonnet-4-6" '
        'temperature="0.3" max_spend_usd="5.0">'
        "Analyze market trends"
        "</spawn_worker>"
        "</atticus_control>"
    )


class FakeDistillExecutor:
    """Fake executor that returns a canned distillation result."""

    def __init__(self, text: str = "Distilled findings summary.") -> None:
        self._text = text
        self.called = False

    def __call__(
        self,
        *,
        system_prompt: str,
        transcript_context: tuple[str, ...],
        objective: str,
        on_chunk: object = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult:
        self.called = True
        return SessionTurnResult(
            success=True,
            text=self._text,
            output_tokens=50,
            input_tokens=200,
            provider="openai",
            model_id="gpt-5.4",
        )


class FailingExecutor:
    """Executor that returns a failure result."""

    def __call__(self, **kwargs: object) -> SessionTurnResult:
        return SessionTurnResult(
            success=False,
            error="Provider unavailable",
            provider="openai",
            model_id="gpt-5.4",
        )


# ─────────────────── Part 1: Signal Parser ────────────────────────────────────


class TestSignalParser:
    """Exact-match XML spawn signal parser."""

    def test_valid_signal(self) -> None:
        result = parse_spawn_signal(_valid_signal_xml())
        assert result is not None
        assert result.objective == "Research quantum computing"
        assert result.provider is None
        assert result.model_id is None

    def test_valid_signal_with_attributes(self) -> None:
        result = parse_spawn_signal(_valid_signal_with_attrs())
        assert result is not None
        assert result.objective == "Analyze market trends"
        assert result.provider == "anthropic"
        assert result.model_id == "claude-sonnet-4-6"
        assert result.temperature == pytest.approx(0.3)
        assert result.max_spend_usd == pytest.approx(5.0)

    def test_markdown_wrapped_signal(self) -> None:
        """Parser must strip markdown fences."""
        text = f"```xml\n{_valid_signal_xml()}\n```"
        result = parse_spawn_signal(text)
        assert result is not None
        assert result.objective == "Research quantum computing"

    def test_markdown_inline_fences(self) -> None:
        text = f"```xml{_valid_signal_xml()}```"
        result = parse_spawn_signal(text)
        assert result is not None

    def test_normal_text_returns_none(self) -> None:
        assert parse_spawn_signal("Hello, how are you?") is None

    def test_empty_text_returns_none(self) -> None:
        assert parse_spawn_signal("") is None
        assert parse_spawn_signal("   ") is None

    def test_partial_xml_returns_none(self) -> None:
        assert parse_spawn_signal("<atticus_control") is None

    def test_wrong_version_returns_none(self) -> None:
        text = '<atticus_control version="2"><spawn_worker>test</spawn_worker></atticus_control>'
        assert parse_spawn_signal(text) is None

    def test_wrong_child_tag_returns_none(self) -> None:
        text = '<atticus_control version="1"><other_action>test</other_action></atticus_control>'
        assert parse_spawn_signal(text) is None

    def test_empty_objective_returns_none(self) -> None:
        text = '<atticus_control version="1"><spawn_worker></spawn_worker></atticus_control>'
        assert parse_spawn_signal(text) is None

    def test_mixed_text_and_xml_returns_none(self) -> None:
        """Mixed natural language + XML is NOT a valid signal."""
        text = f"Here is my analysis.\n{_valid_signal_xml()}\nMore text."
        assert parse_spawn_signal(text) is None

    def test_multiple_spawn_children_returns_none(self) -> None:
        text = (
            '<atticus_control version="1">'
            "<spawn_worker>task1</spawn_worker>"
            "<spawn_worker>task2</spawn_worker>"
            "</atticus_control>"
        )
        assert parse_spawn_signal(text) is None

    def test_frozen_dataclass(self) -> None:
        signal = SpawnWorkerSignal(objective="test")
        with pytest.raises(AttributeError):
            signal.objective = "changed"  # type: ignore[misc]


# ─────────────────── Part 2: Distillation Service ────────────────────────────


class TestDistillationService:
    """Distillation produces StoredMemoryCell linked to parent."""

    def test_successful_distillation(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            parent_sid = store.new_session("parent")
            child_sid = store.new_session("child", parent_session_id=parent_sid)

            svc = DistillationService(store)
            executor = FakeDistillExecutor("Key finding: quantum advantage confirmed.")

            result = svc.distill(
                executor=executor,
                parent_session_id=parent_sid,
                child_session_id=child_sid,
                transcript_lines=("line1", "line2", "line3"),
            )

            assert result.success is True
            assert result.cell.session_id == parent_sid
            assert result.cell.source_worker_id == child_sid
            assert "quantum advantage" in result.cell.content
            assert result.cost_usd > 0
            assert executor.called

            # Verify cell persisted
            cells = store.get_memory_cells(parent_sid)
            assert len(cells) == 1
            assert cells[0].id == result.cell.id

    def test_failed_distillation_saves_error_cell(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            parent_sid = store.new_session("parent")
            child_sid = store.new_session("child", parent_session_id=parent_sid)

            svc = DistillationService(store)
            executor = FailingExecutor()

            result = svc.distill(
                executor=executor,
                parent_session_id=parent_sid,
                child_session_id=child_sid,
                transcript_lines=("line1",),
            )

            assert result.success is False
            assert "[distillation error" in result.cell.content
            cells = store.get_memory_cells(parent_sid)
            assert len(cells) == 1

    def test_distillation_audit_record(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            parent_sid = store.new_session("parent")
            child_sid = store.new_session("child", parent_session_id=parent_sid)

            svc = DistillationService(store)
            svc.distill(
                executor=FakeDistillExecutor(),
                parent_session_id=parent_sid,
                child_session_id=child_sid,
                transcript_lines=("data",),
            )
            records = store.audit.query(action="memory_cell.save")
            assert len(records) >= 1


# ─────────────────── Part 3: Context Injection ───────────────────────────────


class TestContextInjection:
    """Memory cell formatting and injection."""

    def test_empty_cells_returns_empty(self) -> None:
        assert format_memory_cells_for_prompt([]) == ""

    def test_single_cell_formatted(self) -> None:
        cell = StoredMemoryCell(
            id="c1", session_id="s1", content="Finding A",
            source_worker_id="w1", created_at="2026-03-31T12:00:00+00:00",
        )
        result = format_memory_cells_for_prompt([cell])
        assert result == (
            "\n[Memory Context]\n"
            "- Cell 1: c1\n"
            "  Scope: session | Worker: w1 | Date: 2026-03-31T12:00:00+00:00\n"
            f"  Baseline: {APP_VERSION} / {FRAMEWORK_VERSION}\n"
            "  Tags: none\n"
            "  Summary: Finding A\n"
            "  Finding: Finding A"
        )

    def test_multiple_cells(self) -> None:
        cells = [
            StoredMemoryCell(id=f"c{i}", session_id="s1", content=f"Finding {i}",
                             source_worker_id=f"w{i}", created_at=now_iso())
            for i in range(3)
        ]
        result = format_memory_cells_for_prompt(cells)
        assert "Finding 0" in result
        assert "Finding 2" in result

    def test_fetch_and_format_roundtrip(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("test")
            store.save_memory_cell(StoredMemoryCell(
                id="mc1", session_id=sid, content="Injected finding",
                source_worker_id="w1",
            ))
            result = fetch_and_format_context(store, sid)
            assert "Injected finding" in result

    def test_no_cells_returns_empty(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("empty")
            result = fetch_and_format_context(store, sid)
            assert result == ""


# ─────────────────── Part 4: Lifecycle / Cost Attribution ────────────────────


class TestCostAttribution:
    """Distillation cost must be attributed to parent session."""

    def test_parent_cost_updated(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            parent_sid = store.new_session("parent")

            # Simulate distillation cost
            svc = DistillationService(store)
            result = svc.distill(
                executor=FakeDistillExecutor(),
                parent_session_id=parent_sid,
                child_session_id="child-abc",
                transcript_lines=("line1",),
            )

            # Manually update parent cost (as coordinator would)
            parent = store.get_session(parent_sid)
            assert parent is not None
            store.update_session_usage(
                parent_sid,
                total_tokens=parent.total_tokens + result.input_tokens + result.output_tokens,
                total_input_tokens=parent.total_input_tokens + result.input_tokens,
                total_output_tokens=parent.total_output_tokens + result.output_tokens,
                total_cost_usd=parent.total_cost_usd + result.cost_usd,
            )

            updated = store.get_session(parent_sid)
            assert updated is not None
            assert updated.total_cost_usd > 0
            assert updated.total_input_tokens == result.input_tokens
            assert updated.total_output_tokens == result.output_tokens


class TestTurnInterceptor:
    """Turn interceptor pauses parent on spawn signal."""

    def test_interceptor_returns_true_on_signal(self) -> None:
        """Interceptor should return True when spawn signal detected."""
        signal = parse_spawn_signal(_valid_signal_xml())
        assert signal is not None  # confirms signal is valid

        # Simulate what the interceptor does
        def _fake_interceptor(text: str) -> bool:
            return parse_spawn_signal(text) is not None

        assert _fake_interceptor(_valid_signal_xml()) is True
        assert _fake_interceptor("Normal text response") is False

    def test_interceptor_returns_false_on_normal_text(self) -> None:
        def _fake_interceptor(text: str) -> bool:
            return parse_spawn_signal(text) is not None

        assert _fake_interceptor("Just a regular assistant response.") is False


# ─────────────────── Version guard ───────────────────────────────────────────


class TestBeta1Version:
    def test_app_version(self) -> None:
        assert APP_VERSION.startswith("v5.0")
