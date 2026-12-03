"""
tests/test_alpha4.py
────────────────────
v5.0.0-alpha.4 acceptance tests:
  Part 1 — Headless worker compatibility (no Tkinter imports)
  Part 2 — WorkerRegistry
  Part 3 — Budget enforcement at turn-completion seam
  Part 4 — WorkerFactory child spawning
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from core.events import OUTPUT_CHUNK
from core.profiles import MissionProfile
from core.session import SessionState, WorkerSession
from core.session_executor import SessionTurnResult
from core.types import ProgramSettings, SecretStr, WorkerConfigOverride
from core.work_chunk import WorkChunk
from persistence.sqlite_store import SqliteStore
from services.worker_registry import WorkerRegistry

# ─────────────────── Helpers ──────────────────────────────────────────────────


def _make_profile(
    *,
    autonomous: bool = True,
    multi_turn: bool = True,
    max_auto_turns: int = 5,
    max_spend_usd: float | None = None,
) -> MissionProfile:
    return MissionProfile(
        profile_id="test-profile",
        goal="test objective",
        provider="openai",
        model="gpt-5.4",
        system_prompt="test",
        operator_seed_instructions="",
        autonomous=autonomous,
        multi_turn=multi_turn,
        max_auto_turns=max_auto_turns,
        provider_rotation=("openai",),
        max_spend_usd=max_spend_usd,
    )


def _make_chunk() -> WorkChunk:
    return WorkChunk(
        chunk_id="test-chunk", parent_job_id="test-parent",
        title="Test", objective="test", context="",
    )


class FakeExecutor:
    """Fake executor that returns fixed results for budget testing."""

    def __init__(
        self, *, output_tokens: int = 100, input_tokens: int = 50, text: str = "response"
    ) -> None:
        self._output_tokens = output_tokens
        self._input_tokens = input_tokens
        self._text = text
        self.call_count = 0

    def __call__(
        self,
        *,
        system_prompt: str,
        transcript_context: tuple[str, ...],
        objective: str,
        on_chunk: object = None,
        stop_event: threading.Event | None = None,
    ) -> SessionTurnResult:
        self.call_count += 1
        return SessionTurnResult(
            success=True,
            text=self._text,
            output_tokens=self._output_tokens,
            input_tokens=self._input_tokens,
            provider="openai",
            model_id="gpt-5.4",
        )


def _fixed_cost_estimator(
    provider: str, model_id: str, input_tokens: int, output_tokens: int
) -> float:
    """Return a predictable cost for testing: $0.01 per turn."""
    return 0.01


def _expensive_cost_estimator(
    provider: str, model_id: str, input_tokens: int, output_tokens: int
) -> float:
    """Return $1.00 per turn to trigger budget quickly."""
    return 1.00


# ─────────────────── Part 1: Headless compatibility ──────────────────────────


class TestHeadlessCompatibility:
    """WorkerSession must run without Tkinter."""

    def test_session_module_no_tkinter_import(self) -> None:
        import core.session as mod
        source = Path(mod.__file__).read_text()  # type: ignore[arg-type]
        # Check for actual import statements, not docstring mentions
        for line in source.splitlines():
            stripped = line.strip()
            if stripped.startswith(("#", '"', "'")):
                continue
            assert "import tkinter" not in stripped, f"Found tkinter import: {stripped}"

    def test_factory_module_no_tkinter_import(self) -> None:
        import services.worker_factory as mod
        source = Path(mod.__file__).read_text()  # type: ignore[arg-type]
        for line in source.splitlines():
            stripped = line.strip()
            if stripped.startswith(("#", '"', "'")):
                continue
            assert "import tkinter" not in stripped, f"Found tkinter import: {stripped}"

    def test_registry_module_no_tkinter_import(self) -> None:
        import services.worker_registry as mod
        source = Path(mod.__file__).read_text()  # type: ignore[arg-type]
        for line in source.splitlines():
            stripped = line.strip()
            if stripped.startswith(("#", '"', "'")):
                continue
            assert "import tkinter" not in stripped, f"Found tkinter import: {stripped}"

    def test_child_runs_without_ui(self) -> None:
        """A WorkerSession with an executor runs to completion headlessly."""
        executor = FakeExecutor()
        profile = _make_profile(autonomous=False, multi_turn=False)
        session = WorkerSession(
            chunk=_make_chunk(),
            profile=profile,
            executor=executor,
        )
        session.start()
        # Wait for completion
        for _ in range(200):
            if session.state in (SessionState.COMPLETED, SessionState.FAILED):
                break
            time.sleep(0.02)
        assert session.state == SessionState.COMPLETED
        assert executor.call_count == 1


# ─────────────────── Part 2: WorkerRegistry ──────────────────────────────────


class TestWorkerRegistry:
    """WorkerRegistry must track active sessions."""

    def test_register_and_get(self) -> None:
        registry = WorkerRegistry()
        session = WorkerSession(chunk=_make_chunk(), profile=_make_profile())
        registry.register(session)
        assert registry.get(session.session_id) is session

    def test_get_nonexistent(self) -> None:
        registry = WorkerRegistry()
        assert registry.get("nonexistent") is None

    def test_deregister(self) -> None:
        registry = WorkerRegistry()
        session = WorkerSession(chunk=_make_chunk(), profile=_make_profile())
        registry.register(session)
        removed = registry.deregister(session.session_id)
        assert removed is session
        assert registry.get(session.session_id) is None

    def test_deregister_nonexistent(self) -> None:
        registry = WorkerRegistry()
        assert registry.deregister("missing") is None

    def test_active_ids(self) -> None:
        registry = WorkerRegistry()
        s1 = WorkerSession(chunk=_make_chunk(), profile=_make_profile())
        s2 = WorkerSession(chunk=_make_chunk(), profile=_make_profile())
        registry.register(s1)
        registry.register(s2)
        ids = registry.active_ids()
        assert s1.session_id in ids
        assert s2.session_id in ids

    def test_active_count(self) -> None:
        registry = WorkerRegistry()
        assert registry.active_count() == 0
        session = WorkerSession(chunk=_make_chunk(), profile=_make_profile())
        registry.register(session)
        assert registry.active_count() == 1
        registry.deregister(session.session_id)
        assert registry.active_count() == 0

    def test_all_workers(self) -> None:
        registry = WorkerRegistry()
        session = WorkerSession(chunk=_make_chunk(), profile=_make_profile())
        registry.register(session)
        workers = registry.all_workers()
        assert len(workers) == 1
        assert workers[0] is session


# ─────────────────── Part 3: Budget enforcement ──────────────────────────────


class TestBudgetEnforcement:
    """Budget enforcement must pause worker when cost exceeds max_spend_usd."""

    def test_no_budget_runs_to_completion(self) -> None:
        """Without max_spend_usd, worker runs normally."""
        executor = FakeExecutor()
        profile = _make_profile(autonomous=False, multi_turn=False, max_spend_usd=None)
        session = WorkerSession(
            chunk=_make_chunk(), profile=profile,
            executor=executor, cost_estimator=_fixed_cost_estimator,
        )
        session.start()
        for _ in range(200):
            if session.state in (SessionState.COMPLETED, SessionState.FAILED):
                break
            time.sleep(0.02)
        assert session.state == SessionState.COMPLETED

    def test_budget_exceeded_pauses(self) -> None:
        """Worker pauses when cumulative cost exceeds max_spend_usd."""
        executor = FakeExecutor()
        # $0.005 budget with $1.00/turn cost → exceeds after 1st turn
        profile = _make_profile(
            autonomous=True, multi_turn=True,
            max_auto_turns=10, max_spend_usd=0.005,
        )

        def _factory(prov: str) -> FakeExecutor:
            return executor

        session = WorkerSession(
            chunk=_make_chunk(), profile=profile,
            executor_factory=_factory,
            cost_estimator=_expensive_cost_estimator,
        )
        session.start()
        # Wait for pause
        for _ in range(200):
            if session.state == SessionState.PAUSED_FOR_OPERATOR:
                break
            time.sleep(0.02)
        assert session.state == SessionState.PAUSED_FOR_OPERATOR

        # Check transcript contains budget message
        events = session.drain_events()
        budget_events = [
            e for e in events
            if e.event_type == OUTPUT_CHUNK
            and "Budget limit" in str(e.payload.get("text", ""))
        ]
        assert len(budget_events) >= 1

    def test_budget_exceeded_resumes_on_instruction(self) -> None:
        """After budget pause, operator can send [[DONE]] to complete."""
        executor = FakeExecutor()
        profile = _make_profile(
            autonomous=True, multi_turn=True,
            max_auto_turns=10, max_spend_usd=0.005,
        )

        def _factory(prov: str) -> FakeExecutor:
            return executor

        session = WorkerSession(
            chunk=_make_chunk(), profile=profile,
            executor_factory=_factory,
            cost_estimator=_expensive_cost_estimator,
        )
        session.start()
        # Wait for pause
        for _ in range(200):
            if session.state == SessionState.PAUSED_FOR_OPERATOR:
                break
            time.sleep(0.02)
        assert session.state == SessionState.PAUSED_FOR_OPERATOR

        # Send [[DONE]] to complete
        session.send_instruction("[[DONE]]")
        for _ in range(200):
            if session.state == SessionState.COMPLETED:
                break
            time.sleep(0.02)
        assert session.state == SessionState.COMPLETED

    def test_no_cost_estimator_skips_enforcement(self) -> None:
        """Without cost_estimator, budget is not enforced even with limit."""
        executor = FakeExecutor()
        profile = _make_profile(
            autonomous=False, multi_turn=False, max_spend_usd=0.001,
        )
        session = WorkerSession(
            chunk=_make_chunk(), profile=profile,
            executor=executor,
            cost_estimator=None,  # no estimator
        )
        session.start()
        for _ in range(200):
            if session.state in (SessionState.COMPLETED, SessionState.FAILED):
                break
            time.sleep(0.02)
        assert session.state == SessionState.COMPLETED


# ─────────────────── Part 4: WorkerFactory ───────────────────────────────────


class TestWorkerFactoryDB:
    """WorkerFactory must create child sessions linked to parent."""

    @pytest.fixture(autouse=True)
    def offline_factory(self, monkeypatch):
        # Exercise real startup and registration without starting an SDK client.
        from services import worker_factory

        workers = []
        start = WorkerSession.start

        def record_start(worker):
            workers.append(worker)
            start(worker)

        monkeypatch.setattr(worker_factory, "ProviderTurnAdapter", lambda **_: FakeExecutor(text="[[DONE]]"))
        monkeypatch.setattr(WorkerSession, "start", record_start)
        yield
        for worker in workers:
            worker.cancel_and_discard()
            worker._thread.join(timeout=5)
            assert not worker._thread.is_alive()

    def test_spawn_creates_child_session(self, tmp_path: Path) -> None:
        """Factory creates a DB session with parent_session_id."""
        from services.worker_factory import WorkerFactory

        with SqliteStore(tmp_path / "test.db") as store:
            registry = WorkerRegistry()
            cfg = _make_test_config()
            factory = WorkerFactory(store, registry, lambda: cfg)

            parent_sid = store.new_session("parent", objective="parent objective")
            child_sid = factory.spawn_worker(
                parent_session_id=parent_sid,
                objective="child research task",
            )
            # Verify DB linkage
            child_info = store.get_session(child_sid)
            assert child_info is not None
            assert child_info.parent_session_id == parent_sid
            assert "child research task" in child_info.objective

    def test_spawn_registers_worker(self, tmp_path: Path) -> None:
        """Factory registers the worker in the registry."""
        from services.worker_factory import WorkerFactory

        with SqliteStore(tmp_path / "test.db") as store:
            registry = WorkerRegistry()
            cfg = _make_test_config()
            factory = WorkerFactory(store, registry, lambda: cfg)

            parent_sid = store.new_session("parent")
            factory.spawn_worker(parent_session_id=parent_sid, objective="test")
            assert registry.active_count() == 1

    def test_spawn_with_override(self, tmp_path: Path) -> None:
        """Factory applies WorkerConfigOverride."""
        from services.worker_factory import WorkerFactory

        with SqliteStore(tmp_path / "test.db") as store:
            registry = WorkerRegistry()
            cfg = _make_test_config()
            factory = WorkerFactory(store, registry, lambda: cfg)

            parent_sid = store.new_session("parent")
            override = WorkerConfigOverride(
                model_id="gpt-5.4-mini",
                max_spend_usd=5.0,
            )
            child_sid = factory.spawn_worker(
                parent_session_id=parent_sid,
                objective="override test",
                override=override,
            )
            assert child_sid  # non-empty
            assert registry.active_count() == 1


def _make_test_config() -> ProgramSettings:
    """Create a minimal ProgramSettings for factory tests."""
    return ProgramSettings(
        openai_key=SecretStr("test-key"),
        anthropic_key=SecretStr("test-key"),
        gemini_key=SecretStr("test-key"),
    )
