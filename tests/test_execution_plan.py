"""tests/test_execution_plan.py — ExecutionPlan, RunState, and LoopEngine."""

from __future__ import annotations

import time

import pytest

from core.execution_plan import (
    ABSOLUTE_MAX_TURNS,
    ManualHaltRule,
    MaxTurnsRule,
    RetryPolicy,
    RoutingMode,
    RunState,
    StopReason,
    make_plan,
)
from services.loop_engine import EngineCallbacks, LoopEngine, TurnRequest

# ── ExecutionPlan ────────────────────────────────────────────────────────────


class TestExecutionPlan:
    def test_plan_is_frozen(self) -> None:
        plan = make_plan(routing_mode=RoutingMode.SINGLE, participant_order=("openai",))
        with pytest.raises(AttributeError):
            plan.routing_mode = RoutingMode.MANUAL  # type: ignore[misc]

    def test_make_plan_generates_unique_ids(self) -> None:
        p1 = make_plan(routing_mode=RoutingMode.SINGLE, participant_order=("openai",))
        p2 = make_plan(routing_mode=RoutingMode.SINGLE, participant_order=("openai",))
        assert p1.plan_id != p2.plan_id

    def test_make_plan_caps_max_turns_at_safety_ceiling(self) -> None:
        plan = make_plan(
            routing_mode=RoutingMode.ROUND_ROBIN,
            participant_order=("openai",),
            max_turns=9999,
        )
        rule = plan.stop_rules[0]
        assert isinstance(rule, MaxTurnsRule)
        assert rule.value == ABSOLUTE_MAX_TURNS

    def test_make_plan_defaults_starter_to_first_participant(self) -> None:
        plan = make_plan(
            routing_mode=RoutingMode.ROUND_ROBIN,
            participant_order=("anthropic", "openai"),
        )
        assert plan.starter_provider == "anthropic"

    def test_make_plan_explicit_starter(self) -> None:
        plan = make_plan(
            routing_mode=RoutingMode.ROUND_ROBIN,
            participant_order=("anthropic", "openai"),
            starter_provider="openai",
        )
        assert plan.starter_provider == "openai"

    def test_max_turns_rule_frozen(self) -> None:
        rule = MaxTurnsRule(value=5)
        with pytest.raises(AttributeError):
            rule.value = 10  # type: ignore[misc]

    def test_manual_halt_rule_frozen(self) -> None:
        rule = ManualHaltRule()
        with pytest.raises(AttributeError):
            rule.rule_type = "other"  # type: ignore[misc]


# ── RunState ─────────────────────────────────────────────────────────────────


class TestRunState:
    def _make_state(
        self,
        mode: RoutingMode = RoutingMode.ROUND_ROBIN,
        participants: tuple[str, ...] = ("openai", "anthropic", "gemini"),
        max_turns: int = 10,
    ) -> RunState:
        plan = make_plan(
            routing_mode=mode,
            participant_order=participants,
            max_turns=max_turns,
        )
        return RunState(plan=plan)

    def test_round_robin_cycles_providers(self) -> None:
        state = self._make_state()
        expected = ["openai", "anthropic", "gemini", "openai", "anthropic"]
        for exp in expected:
            assert state.next_provider() == exp
            state.advance()

    def test_single_always_returns_first(self) -> None:
        state = self._make_state(mode=RoutingMode.SINGLE)
        assert state.next_provider() == "openai"
        state.advance()
        assert state.next_provider() == "openai"

    def test_should_stop_at_max_turns(self) -> None:
        state = self._make_state(max_turns=3)
        for _ in range(3):
            assert state.should_stop() is None
            state.advance()
        assert state.should_stop() == StopReason.MAX_TURNS

    def test_should_stop_respects_safety_ceiling(self) -> None:
        state = self._make_state(max_turns=9999)
        state.current_turn_count = ABSOLUTE_MAX_TURNS
        assert state.should_stop() == StopReason.MAX_TURNS

    def test_halt_sets_reason(self) -> None:
        state = self._make_state()
        state.halt(StopReason.MANUAL_HALT)
        assert state.is_halted is True
        assert state.halt_reason == StopReason.MANUAL_HALT

    def test_next_provider_returns_none_when_halted(self) -> None:
        state = self._make_state()
        state.halt(StopReason.MANUAL_HALT)
        assert state.next_provider() is None

    def test_next_provider_returns_none_when_no_participants(self) -> None:
        state = self._make_state(participants=())
        assert state.next_provider() is None

    def test_advance_increments_turn_count(self) -> None:
        state = self._make_state()
        assert state.current_turn_count == 0
        state.advance()
        assert state.current_turn_count == 1

    def test_manual_mode_returns_current(self) -> None:
        state = self._make_state(mode=RoutingMode.MANUAL)
        assert state.next_provider() == "openai"
        state.current_participant_index = 2
        assert state.next_provider() == "gemini"


# ── LoopEngine ───────────────────────────────────────────────────────────────


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
class TestLoopEngine:
    def _make_executor(
        self, *, succeed: bool = True, delay: float = 0.0
    ) -> tuple[list[tuple[str, int]], callable]:
        """Return (log, executor) where executor records calls."""
        call_log: list[tuple[str, int]] = []

        def executor(request: TurnRequest) -> bool:
            if delay > 0:
                time.sleep(delay)
            call_log.append((request.provider, request.turn_number))
            return succeed

        return call_log, executor

    def test_round_robin_executes_correct_sequence(self) -> None:
        plan = make_plan(
            routing_mode=RoutingMode.ROUND_ROBIN,
            participant_order=("openai", "anthropic", "gemini"),
            max_turns=6,
        )
        call_log, executor = self._make_executor()
        engine = LoopEngine(plan, executor)
        engine.start()
        engine._thread.join(timeout=5)  # type: ignore[union-attr]

        assert len(call_log) == 6
        providers = [p for p, _ in call_log]
        assert providers == ["openai", "anthropic", "gemini", "openai", "anthropic", "gemini"]

    def test_max_turns_enforcement(self) -> None:
        plan = make_plan(
            routing_mode=RoutingMode.ROUND_ROBIN,
            participant_order=("openai",),
            max_turns=3,
        )
        call_log, executor = self._make_executor()
        engine = LoopEngine(plan, executor)
        engine.start()
        engine._thread.join(timeout=5)  # type: ignore[union-attr]

        assert len(call_log) == 3
        assert engine.state.is_halted
        assert engine.state.halt_reason == StopReason.MAX_TURNS

    def test_manual_interruption(self) -> None:
        plan = make_plan(
            routing_mode=RoutingMode.ROUND_ROBIN,
            participant_order=("openai",),
            max_turns=100,
        )
        call_log, executor = self._make_executor(delay=0.01)
        engine = LoopEngine(plan, executor)
        engine.start()
        time.sleep(0.05)
        engine.request_stop()
        engine._thread.join(timeout=5)  # type: ignore[union-attr]

        assert engine.state.is_halted
        assert len(call_log) < 100

    def test_single_mode_executes_one_turn(self) -> None:
        plan = make_plan(
            routing_mode=RoutingMode.SINGLE,
            participant_order=("anthropic",),
            max_turns=10,
        )
        call_log, executor = self._make_executor()
        engine = LoopEngine(plan, executor)
        engine.start()
        engine._thread.join(timeout=5)  # type: ignore[union-attr]

        assert len(call_log) == 1
        assert call_log[0] == ("anthropic", 1)
        assert engine.state.halt_reason == StopReason.COMPLETED

    def test_failed_turn_halts_engine(self) -> None:
        plan = make_plan(
            routing_mode=RoutingMode.ROUND_ROBIN,
            participant_order=("openai",),
            max_turns=10,
        )
        call_log, executor = self._make_executor(succeed=False)
        engine = LoopEngine(plan, executor)
        engine.start()
        engine._thread.join(timeout=5)  # type: ignore[union-attr]

        assert len(call_log) == 1
        assert engine.state.halt_reason == StopReason.ERROR

    def test_no_participants_halts_immediately(self) -> None:
        plan = make_plan(
            routing_mode=RoutingMode.ROUND_ROBIN,
            participant_order=(),
            max_turns=10,
        )
        call_log, executor = self._make_executor()
        engine = LoopEngine(plan, executor)
        engine.start()
        engine._thread.join(timeout=5)  # type: ignore[union-attr]

        assert len(call_log) == 0
        assert engine.state.halt_reason == StopReason.NO_PARTICIPANTS

    def test_callbacks_invoked(self) -> None:
        starts: list[tuple[str, int]] = []
        completes: list[tuple[str, int]] = []
        halts: list[StopReason] = []

        callbacks = EngineCallbacks(
            on_turn_start=lambda p, t: starts.append((p, t)),
            on_turn_complete=lambda p, t: completes.append((p, t)),
            on_run_halted=lambda r: halts.append(r),
        )
        plan = make_plan(
            routing_mode=RoutingMode.ROUND_ROBIN,
            participant_order=("openai", "anthropic"),
            max_turns=2,
        )
        _, executor = self._make_executor()
        engine = LoopEngine(plan, executor, callbacks)
        engine.start()
        engine._thread.join(timeout=5)  # type: ignore[union-attr]

        assert starts == [("openai", 1), ("anthropic", 2)]
        assert completes == [("openai", 1), ("anthropic", 2)]
        assert halts == [StopReason.MAX_TURNS]

    def test_is_running_property(self) -> None:
        plan = make_plan(
            routing_mode=RoutingMode.ROUND_ROBIN,
            participant_order=("openai",),
            max_turns=1,
        )
        _, executor = self._make_executor(delay=0.05)
        engine = LoopEngine(plan, executor)
        assert engine.is_running is False
        engine.start()
        assert engine.is_running is True
        engine._thread.join(timeout=5)  # type: ignore[union-attr]
        assert engine.is_running is False

    def test_manual_mode_runs_one_turn(self) -> None:
        plan = make_plan(
            routing_mode=RoutingMode.MANUAL,
            participant_order=("openai", "anthropic"),
            max_turns=10,
        )
        call_log, executor = self._make_executor()
        engine = LoopEngine(plan, executor)
        engine.start()
        engine._thread.join(timeout=5)  # type: ignore[union-attr]

        assert len(call_log) == 1
        assert engine.state.halt_reason == StopReason.COMPLETED


def test_fallback_policy_can_be_attached_to_plan() -> None:
    from core.execution_plan import FallbackRoutingPolicy

    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai", "anthropic"),
        fallback_policy=FallbackRoutingPolicy(fallback_provider="openai"),
    )

    assert plan.fallback_policy is not None
    assert plan.fallback_policy.fallback_provider == "openai"


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_metrics_callback_invoked_for_typed_result() -> None:
    from services.loop_engine import TurnExecutionResult, TurnMetrics

    seen: list[TurnMetrics] = []
    callbacks = EngineCallbacks(on_turn_metrics=seen.append)
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai",),
        max_turns=1,
    )

    def executor(request: TurnRequest) -> TurnExecutionResult:
        return TurnExecutionResult(
            success=True,
            metrics=TurnMetrics(
                provider=request.provider,
                turn_number=request.turn_number,
                success=True,
                latency_ms=5,
                token_count=12,
                estimated_cost_usd=None,
            ),
        )

    engine = LoopEngine(plan, executor, callbacks)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    assert len(seen) == 1
    assert seen[0].provider == "openai"
    assert seen[0].token_count == 12


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_failed_turn_routes_once_to_fallback_provider_without_consuming_turn_slot() -> None:
    from core.execution_plan import FallbackRoutingPolicy
    from services.loop_engine import TurnExecutionResult

    calls: list[tuple[str, int]] = []
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai", "anthropic", "gemini"),
        max_turns=2,
        fallback_policy=FallbackRoutingPolicy(fallback_provider="gemini"),
    )

    def executor(request: TurnRequest) -> TurnExecutionResult:
        calls.append((request.provider, request.turn_number))
        if request.provider == "openai":
            return TurnExecutionResult(success=False)
        return TurnExecutionResult(success=True)

    engine = LoopEngine(plan, executor)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    assert calls == [("openai", 1), ("gemini", 1), ("anthropic", 2)]
    assert engine.state.halt_reason == StopReason.MAX_TURNS


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_stream_callback_invoked_for_bindable_executor() -> None:
    seen: list[tuple[str, int, str]] = []
    callbacks = EngineCallbacks(
        on_turn_stream=lambda provider, turn_number, chunk: seen.append(
            (provider, turn_number, chunk)
        )
    )
    plan = make_plan(
        routing_mode=RoutingMode.SINGLE,
        participant_order=("openai",),
        max_turns=1,
    )

    from services.loop_engine import TurnExecutionResult

    class Executor:
        def __init__(self) -> None:
            self._stream_callback = None

        def set_stream_callback(self, callback):
            self._stream_callback = callback

        def __call__(self, request: TurnRequest) -> TurnExecutionResult:
            assert self._stream_callback is not None
            self._stream_callback(request.provider, request.turn_number, "hello")
            return TurnExecutionResult(success=True)

    engine = LoopEngine(plan, Executor(), callbacks)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    assert seen == [("openai", 1, "hello")]


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_retry_policy_retries_same_provider_once_before_halt() -> None:
    from services.loop_engine import TurnExecutionResult, TurnMetrics

    calls: list[tuple[str, int]] = []
    seen: list[TurnMetrics] = []
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai",),
        max_turns=2,
        retry_policy=RetryPolicy(max_attempts=2, retry_on_error=True),
    )

    def executor(request: TurnRequest) -> TurnExecutionResult:
        calls.append((request.provider, request.turn_number))
        return TurnExecutionResult(
            success=False,
            retryable=True,
            retry_cause="error",
            metrics=TurnMetrics(
                provider=request.provider,
                turn_number=request.turn_number,
                success=False,
                latency_ms=5,
                token_count=None,
                estimated_cost_usd=None,
                error_message="boom",
            ),
        )

    engine = LoopEngine(plan, executor, EngineCallbacks(on_turn_metrics=seen.append))
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    assert calls == [("openai", 1), ("openai", 1)]
    assert [m.retry_count for m in seen] == [0, 1]
    assert engine.state.halt_reason == StopReason.ERROR


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_retry_success_precedes_fallback_routing() -> None:
    from core.execution_plan import FallbackRoutingPolicy
    from services.loop_engine import TurnExecutionResult

    calls: list[tuple[str, int]] = []
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai", "anthropic"),
        max_turns=1,
        retry_policy=RetryPolicy(max_attempts=2, retry_on_error=True),
        fallback_policy=FallbackRoutingPolicy(fallback_provider="anthropic"),
    )

    def executor(request: TurnRequest) -> TurnExecutionResult:
        calls.append((request.provider, request.turn_number))
        if len(calls) == 1:
            return TurnExecutionResult(success=False, retryable=True, retry_cause="error")
        return TurnExecutionResult(success=True)

    engine = LoopEngine(plan, executor)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    assert calls == [("openai", 1), ("openai", 1)]
    assert engine.state.halt_reason == StopReason.MAX_TURNS


def test_compression_policy_can_be_attached_to_plan() -> None:
    from core.execution_plan import CompressionPolicy

    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai", "anthropic"),
        compression_policy=CompressionPolicy(interval_turns=3, compressor_provider="openai"),
    )

    assert plan.compression_policy is not None
    assert plan.compression_policy.interval_turns == 3
    assert plan.compression_policy.compressor_provider == "openai"


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_compression_executes_background_turn_without_consuming_turn_slot() -> None:
    from core.execution_plan import CompressionPolicy

    calls: list[tuple[str, int, bool, str]] = []
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai",),
        max_turns=2,
        compression_policy=CompressionPolicy(interval_turns=1, compressor_provider="gemini"),
    )

    def executor(request: TurnRequest) -> bool:
        calls.append((request.provider, request.turn_number, request.background_turn, request.purpose))
        return True

    engine = LoopEngine(plan, executor)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    # Normal turn 1, then compression fires at turn_count=1 as background, then normal turn 2
    assert calls == [
        ("openai", 1, False, "normal"),
        ("gemini", 2, True, "compression"),
        ("openai", 2, False, "normal"),
    ]
    assert engine.state.halt_reason == StopReason.MAX_TURNS


# ── Sprint a22: TurnRequest & background-turn isolation ──────────────────────


def test_turn_request_is_frozen() -> None:
    req = TurnRequest(provider="openai", turn_number=1)
    with pytest.raises(AttributeError):
        req.provider = "anthropic"  # type: ignore[misc]


def test_turn_request_defaults() -> None:
    req = TurnRequest(provider="openai", turn_number=1)
    assert req.background_turn is False
    assert req.purpose == "normal"


def test_turn_request_background_fields() -> None:
    req = TurnRequest(provider="gemini", turn_number=5, background_turn=True, purpose="compression")
    assert req.background_turn is True
    assert req.purpose == "compression"


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_background_compression_failure_does_not_halt_engine() -> None:
    """If the background compression turn fails, the engine continues normally."""
    from core.execution_plan import CompressionPolicy
    from services.loop_engine import TurnExecutionResult

    calls: list[tuple[str, bool]] = []
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai",),
        max_turns=2,
        compression_policy=CompressionPolicy(interval_turns=1, compressor_provider="gemini"),
    )

    def executor(request: TurnRequest) -> TurnExecutionResult:
        calls.append((request.provider, request.background_turn))
        if request.background_turn:
            return TurnExecutionResult(success=False)
        return TurnExecutionResult(success=True)

    engine = LoopEngine(plan, executor)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    # Background compression failed but engine continued with both normal turns
    assert ("gemini", True) in calls
    normal_calls = [(p, bg) for p, bg in calls if not bg]
    assert len(normal_calls) == 2
    assert engine.state.halt_reason == StopReason.MAX_TURNS


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_background_compression_exception_does_not_halt_engine() -> None:
    """If the background compression turn raises, the engine continues normally."""
    from core.execution_plan import CompressionPolicy

    calls: list[tuple[str, bool]] = []
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai",),
        max_turns=2,
        compression_policy=CompressionPolicy(interval_turns=1, compressor_provider="gemini"),
    )

    def executor(request: TurnRequest) -> bool:
        calls.append((request.provider, request.background_turn))
        if request.background_turn:
            raise RuntimeError("compression boom")
        return True

    engine = LoopEngine(plan, executor)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    assert ("gemini", True) in calls
    normal_calls = [(p, bg) for p, bg in calls if not bg]
    assert len(normal_calls) == 2
    assert engine.state.halt_reason == StopReason.MAX_TURNS


def test_payload_text_returned_in_execution_result() -> None:
    from services.loop_engine import TurnExecutionResult

    result = TurnExecutionResult(success=True, payload_text="summary text")
    assert result.payload_text == "summary text"

    result_no_payload = TurnExecutionResult(success=True)
    assert result_no_payload.payload_text is None


# ── Sprint a23: TranscriptMutation, on_mutation_requested, telemetry ─────────


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_compression_fires_on_mutation_requested_callback() -> None:
    """Successful background compression fires on_mutation_requested with correct data."""
    from core.execution_plan import CompressionPolicy
    from services.loop_engine import TranscriptMutation, TurnExecutionResult

    mutations: list[TranscriptMutation] = []
    callbacks = EngineCallbacks(on_mutation_requested=mutations.append)
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai",),
        max_turns=2,
        compression_policy=CompressionPolicy(
            interval_turns=1,
            compressor_provider="gemini",
            preserve_prefix_turns=1,
            preserve_suffix_turns=3,
        ),
    )

    def executor(request: TurnRequest) -> TurnExecutionResult:
        if request.background_turn:
            return TurnExecutionResult(success=True, payload_text="compressed summary")
        return TurnExecutionResult(success=True)

    engine = LoopEngine(plan, executor, callbacks)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    assert len(mutations) == 1
    assert mutations[0].summary_text == "compressed summary"
    assert mutations[0].preserve_prefix_turns == 1
    assert mutations[0].preserve_suffix_turns == 3
    assert mutations[0].reason == "compression"


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_compression_does_not_fire_mutation_when_payload_empty() -> None:
    """Background compression with empty payload_text does not fire mutation callback."""
    from core.execution_plan import CompressionPolicy
    from services.loop_engine import TranscriptMutation, TurnExecutionResult

    mutations: list[TranscriptMutation] = []
    callbacks = EngineCallbacks(on_mutation_requested=mutations.append)
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai",),
        max_turns=2,
        compression_policy=CompressionPolicy(interval_turns=1, compressor_provider="gemini"),
    )

    def executor(request: TurnRequest) -> TurnExecutionResult:
        if request.background_turn:
            return TurnExecutionResult(success=True, payload_text="")
        return TurnExecutionResult(success=True)

    engine = LoopEngine(plan, executor, callbacks)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    assert mutations == []


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_compression_does_not_fire_mutation_on_failure() -> None:
    """Failed background compression does not fire mutation callback."""
    from core.execution_plan import CompressionPolicy
    from services.loop_engine import TranscriptMutation, TurnExecutionResult

    mutations: list[TranscriptMutation] = []
    callbacks = EngineCallbacks(on_mutation_requested=mutations.append)
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai",),
        max_turns=2,
        compression_policy=CompressionPolicy(interval_turns=1, compressor_provider="gemini"),
    )

    def executor(request: TurnRequest) -> TurnExecutionResult:
        if request.background_turn:
            return TurnExecutionResult(success=False)
        return TurnExecutionResult(success=True)

    engine = LoopEngine(plan, executor, callbacks)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    assert mutations == []


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_stop_during_background_compression_skips_mutation() -> None:
    """If stop is requested during background compression, mutation must not fire."""
    import time as _time

    from core.execution_plan import CompressionPolicy
    from services.loop_engine import TranscriptMutation, TurnExecutionResult

    mutations: list[TranscriptMutation] = []
    callbacks = EngineCallbacks(on_mutation_requested=mutations.append)
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai",),
        max_turns=10,
        compression_policy=CompressionPolicy(interval_turns=1, compressor_provider="gemini"),
    )

    def executor(request: TurnRequest) -> TurnExecutionResult:
        if request.background_turn:
            # Simulate slow compression — engine will be stopped during this
            _time.sleep(0.05)
            return TurnExecutionResult(success=True, payload_text="summary")
        return TurnExecutionResult(success=True)

    engine = LoopEngine(plan, executor, callbacks)
    engine.start()
    # Let turn 1 complete, then stop during compression
    _time.sleep(0.02)
    engine.request_stop()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    # Mutation should not have been applied because stop was requested
    assert mutations == []
    assert engine.state.is_halted


def test_transcript_mutation_is_frozen() -> None:
    from services.loop_engine import TranscriptMutation
    m = TranscriptMutation(summary_text="test")
    with pytest.raises(AttributeError):
        m.summary_text = "other"  # type: ignore[misc]


def test_transcript_mutation_defaults() -> None:
    from services.loop_engine import TranscriptMutation
    m = TranscriptMutation(summary_text="test")
    assert m.preserve_prefix_turns == 0
    assert m.preserve_suffix_turns == 0
    assert m.reason == "compression"


def test_compression_policy_preserve_defaults() -> None:
    from core.execution_plan import CompressionPolicy
    cp = CompressionPolicy(interval_turns=5, compressor_provider="openai")
    assert cp.preserve_prefix_turns == 1
    assert cp.preserve_suffix_turns == 2


def test_compression_policy_negative_preserve_rejected() -> None:
    from core.execution_plan import CompressionPolicy
    with pytest.raises(ValueError, match="preserve_prefix_turns"):
        CompressionPolicy(interval_turns=5, compressor_provider="openai", preserve_prefix_turns=-1)
    with pytest.raises(ValueError, match="preserve_suffix_turns"):
        CompressionPolicy(interval_turns=5, compressor_provider="openai", preserve_suffix_turns=-1)


def test_turn_metrics_new_fields_default_to_none() -> None:
    from services.loop_engine import TurnMetrics
    m = TurnMetrics(provider="openai", turn_number=1, success=True, latency_ms=5,
                    token_count=100, estimated_cost_usd=None)
    assert m.input_tokens is None
    assert m.output_tokens is None
    assert m.model_id is None


def test_turn_metrics_accepts_new_fields() -> None:
    from services.loop_engine import TurnMetrics
    m = TurnMetrics(provider="openai", turn_number=1, success=True, latency_ms=5,
                    token_count=100, estimated_cost_usd=None,
                    input_tokens=50, output_tokens=100, model_id="gpt-4o")
    assert m.input_tokens == 50
    assert m.output_tokens == 100
    assert m.model_id == "gpt-4o"


# ── Sprint a24: BranchRule routing in LoopEngine ─────────────────────────────


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_branch_rule_forces_next_provider() -> None:
    """A matching branch rule overrides round-robin for the next turn."""
    from core.execution_plan import BranchRule, RegexMatchCondition
    from services.loop_engine import TurnExecutionResult

    calls: list[str] = []
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai", "anthropic"),
        max_turns=3,
        branch_rules=(
            BranchRule(
                source_provider="openai",
                condition=RegexMatchCondition(pattern="force_anthropic"),
                target_provider="anthropic",
                priority=0,
            ),
        ),
    )

    def executor(request: TurnRequest) -> TurnExecutionResult:
        calls.append(request.provider)
        text = "force_anthropic" if request.provider == "openai" and len(calls) == 1 else "normal"
        return TurnExecutionResult(success=True, payload_text=text)

    engine = LoopEngine(plan, executor)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    # Turn 1: openai (matches branch → forces anthropic)
    # Turn 2: anthropic (forced by branch)
    # Turn 3: anthropic (normal round-robin continues from where it was)
    assert calls[0] == "openai"
    assert calls[1] == "anthropic"
    assert len(calls) == 3
    assert engine.state.halt_reason == StopReason.MAX_TURNS


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_branch_rule_clears_after_consumption() -> None:
    """forced_next_provider clears after the forced turn executes."""
    from core.execution_plan import BranchRule, RegexMatchCondition
    from services.loop_engine import TurnExecutionResult

    calls: list[str] = []
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai", "anthropic", "gemini"),
        max_turns=4,
        branch_rules=(
            BranchRule(
                source_provider="openai",
                condition=RegexMatchCondition(pattern="branch_once"),
                target_provider="gemini",
                priority=0,
            ),
        ),
    )

    call_count = 0

    def executor(request: TurnRequest) -> TurnExecutionResult:
        nonlocal call_count
        call_count += 1
        calls.append(request.provider)
        text = "branch_once" if request.provider == "openai" and call_count == 1 else "normal"
        return TurnExecutionResult(success=True, payload_text=text)

    engine = LoopEngine(plan, executor)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    # Turn 1: openai (matches → forces gemini)
    # Turn 2: gemini (forced, then clears)
    # Turn 3: anthropic (normal round-robin resumes)
    # Turn 4: gemini (normal round-robin continues)
    assert calls[0] == "openai"
    assert calls[1] == "gemini"
    assert len(calls) == 4


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_no_branch_rules_preserves_round_robin() -> None:
    """Without branch rules, round-robin behaves exactly as before."""
    from services.loop_engine import TurnExecutionResult

    calls: list[str] = []
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai", "anthropic"),
        max_turns=4,
    )

    def executor(request: TurnRequest) -> TurnExecutionResult:
        calls.append(request.provider)
        return TurnExecutionResult(success=True, payload_text="text")

    engine = LoopEngine(plan, executor)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    assert calls == ["openai", "anthropic", "openai", "anthropic"]


def test_forced_next_provider_consumed_in_next_provider() -> None:
    """RunState.forced_next_provider is cleared upon consumption."""
    state = RunState(plan=make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai", "anthropic"),
    ))
    state.forced_next_provider = "gemini"
    assert state.next_provider() == "gemini"
    assert state.forced_next_provider is None
    # Normal round-robin resumes
    assert state.next_provider() == "openai"


def test_forced_next_provider_default_is_none() -> None:
    state = RunState(plan=make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai",),
    ))
    assert state.forced_next_provider is None


@pytest.mark.skip(reason="LoopEngine deprecated (D131)")
def test_fallback_routing_uses_forced_next_provider() -> None:
    """Fallback routing now uses state.forced_next_provider instead of a local variable."""
    from core.execution_plan import FallbackRoutingPolicy
    from services.loop_engine import TurnExecutionResult

    calls: list[str] = []
    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai", "anthropic", "gemini"),
        max_turns=2,
        fallback_policy=FallbackRoutingPolicy(fallback_provider="gemini"),
    )

    def executor(request: TurnRequest) -> TurnExecutionResult:
        calls.append(request.provider)
        if request.provider == "openai":
            return TurnExecutionResult(success=False)
        return TurnExecutionResult(success=True, payload_text="ok")

    engine = LoopEngine(plan, executor)
    engine.start()
    engine._thread.join(timeout=5)  # type: ignore[union-attr]

    assert calls == ["openai", "gemini", "anthropic"]
    assert engine.state.halt_reason == StopReason.MAX_TURNS


def test_branch_rules_on_execution_plan() -> None:
    from core.execution_plan import BranchRule, RegexMatchCondition

    plan = make_plan(
        routing_mode=RoutingMode.ROUND_ROBIN,
        participant_order=("openai",),
        branch_rules=(
            BranchRule(
                source_provider=None,
                condition=RegexMatchCondition(pattern="test"),
                target_provider="anthropic",
            ),
        ),
    )
    assert len(plan.branch_rules) == 1
    assert plan.branch_rules[0].target_provider == "anthropic"


def test_branch_rule_consume_turn_slot_default() -> None:
    from core.execution_plan import BranchRule, RegexMatchCondition

    rule = BranchRule(
        source_provider=None,
        condition=RegexMatchCondition(pattern="x"),
        target_provider="openai",
    )
    assert rule.consume_turn_slot is True
