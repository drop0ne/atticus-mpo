from __future__ import annotations

import queue
from collections.abc import Callable
from typing import cast
from unittest.mock import Mock

import pytest

from core.execution_plan import StopReason
from core.types import ProgramSettings, ProviderName, SecretStr, WorkerMessage
from services.engine_bridge import EngineTurnExecutor, resolve_prompt_config_for_request
from services.loop_engine import TurnRequest
from services.orchestrator import OrchestratorConfig, TurnPolicy


class FakeConversationService:
    def __init__(self, producer: Callable[[queue.Queue[WorkerMessage]], None]) -> None:
        self._producer = producer
        self.finalized: list[tuple[ProviderName, str, int]] = []
        self.committed: list[tuple[ProviderName, str, int]] = []
        self.calls: list[tuple[ProviderName, ProgramSettings, OrchestratorConfig | None, bool, str]] = []

    def request_turn(
        self,
        provider: ProviderName,
        cfg: ProgramSettings,
        result_queue: queue.Queue[WorkerMessage],
        orch: OrchestratorConfig | None = None,
        *,
        background_turn: bool = False,
        purpose: str = "normal",
    ) -> None:
        self.calls.append((provider, cfg, orch, background_turn, purpose))
        self._producer(result_queue)

    def finalize_stream_turn(self, provider: ProviderName, text: str, token_count: int) -> None:
        self.finalized.append((provider, text, token_count))

    def commit_result_turn(self, provider: ProviderName, text: str, token_count: int) -> None:
        self.committed.append((provider, text, token_count))


def _cfg() -> ProgramSettings:
    return ProgramSettings(openai_key=SecretStr("sk-test"), stop_phrase="[[STOP]]")


def _orch() -> OrchestratorConfig:
    return OrchestratorConfig(
        turn_policy=TurnPolicy.BRIDGE,
        starter_provider=ProviderName.OPENAI,
        max_turns=4,
        active_cell_ids=[],
        active_pack_id=None,
        stop_phrase="[[STOP]]",
    )


class TestEngineTurnExecutor:
    def test_successful_turn_returns_metrics_and_commits_result(self) -> None:
        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            result_queue.put({
                "type": "result",
                "provider": ProviderName.OPENAI,
                "text": "ready",
                "token_count": 42,
            })

        svc = FakeConversationService(produce)
        def _orch_single() -> OrchestratorConfig:
            return OrchestratorConfig(
                turn_policy=TurnPolicy.SINGLE,
                starter_provider=ProviderName.OPENAI,
                max_turns=4,
                active_cell_ids=[],
                active_pack_id=None,
                stop_phrase="[[STOP]]",
            )
        executor = EngineTurnExecutor(svc, _cfg, _orch_single)
        result = executor(TurnRequest(provider="openai", turn_number=1))

        assert result.success is True
        assert result.metrics is not None
        assert result.metrics.token_count == 42
        assert svc.committed == [(ProviderName.OPENAI, "ready", 42)]
        assert svc.finalized == []

    def test_stream_chunk_callback_fires_before_stream_done(self) -> None:
        seen: list[tuple[str, int, str]] = []

        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            result_queue.put({"type": "stream_chunk", "chunk": "hel"})
            result_queue.put({"type": "stream_chunk", "chunk": "lo"})
            result_queue.put({
                "type": "stream_done",
                "provider": ProviderName.OPENAI,
                "text": "hello",
                "token_count": 5,
            })

        svc = FakeConversationService(produce)
        executor = EngineTurnExecutor(svc, _cfg, _orch)
        executor.set_stream_callback(lambda provider, turn_number, chunk: seen.append((provider, turn_number, chunk)))
        result = executor(TurnRequest(provider="openai", turn_number=1))

        assert result.success is True
        assert seen == [("openai", 1, "hel"), ("openai", 1, "lo")]
        assert svc.finalized == [(ProviderName.OPENAI, "hello", 5)]

    def test_failed_turn_returns_falsey_result_with_error_metrics(self) -> None:
        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            result_queue.put({
                "type": "error",
                "provider": ProviderName.OPENAI,
                "error": "boom",
            })

        svc = FakeConversationService(produce)
        executor = EngineTurnExecutor(svc, _cfg, _orch)
        result = executor(TurnRequest(provider="openai", turn_number=2))

        assert result.success is False
        assert result.retryable is True
        assert result.retry_cause == "error"
        assert result.metrics is not None
        assert result.metrics.error_message == "boom"
        assert svc.committed == []

    def test_timeout_returns_failure_result(self) -> None:
        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            _ = result_queue

        svc = FakeConversationService(produce)
        executor = EngineTurnExecutor(svc, _cfg, _orch)
        time_values = iter([0.0, 301.0, 301.0])
        import services.engine_bridge as engine_bridge
        original_monotonic = engine_bridge.time.monotonic
        engine_bridge.time.monotonic = lambda: next(time_values)
        try:
            result = executor(TurnRequest(provider="openai", turn_number=3))
        finally:
            engine_bridge.time.monotonic = original_monotonic

        assert result.success is False
        assert result.retryable is True
        assert result.retry_cause == "timeout"
        assert result.metrics is not None
        assert result.metrics.error_message == "Turn timed out after 300 seconds."

    def test_stop_requested_returns_manual_halt_result(self) -> None:
        stop = Mock(side_effect=[False, True])

        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            _ = result_queue

        svc = FakeConversationService(produce)
        executor = EngineTurnExecutor(svc, _cfg, _orch, cancel_requested=cast(Callable[[], bool], stop))
        result = executor(TurnRequest(provider="openai", turn_number=4))

        assert result.success is False
        assert result.stop_requested is True
        assert result.metrics is not None
        assert result.metrics.stop_reason == StopReason.MANUAL_HALT.value

    def test_stop_phrase_requests_completed_halt_for_single_policy(self) -> None:
        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            result_queue.put({
                "type": "result",
                "provider": ProviderName.OPENAI,
                "text": "[[STOP]] done",
                "token_count": 9,
            })

        svc = FakeConversationService(produce)
        def _orch_single() -> OrchestratorConfig:
            return OrchestratorConfig(
                turn_policy=TurnPolicy.SINGLE,
                starter_provider=ProviderName.OPENAI,
                max_turns=4,
                active_cell_ids=[],
                active_pack_id=None,
                stop_phrase="[[STOP]]",
            )
        executor = EngineTurnExecutor(svc, _cfg, _orch_single)
        result = executor(TurnRequest(provider="openai", turn_number=5))

        assert result.success is True
        assert result.halt_reason == StopReason.COMPLETED
        assert result.metrics is not None
        assert result.metrics.stop_reason == "stop_phrase"


# ── Sprint a22: background-turn isolation in bridge ──────────────────────────


class TestBackgroundTurnIsolation:
    def test_background_turn_skips_transcript_commit(self) -> None:
        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            result_queue.put({
                "type": "result",
                "provider": ProviderName.OPENAI,
                "text": "compressed summary",
                "token_count": 30,
            })

        svc = FakeConversationService(produce)
        executor = EngineTurnExecutor(svc, _cfg, _orch)
        result = executor(TurnRequest(
            provider="openai",
            turn_number=1,
            background_turn=True,
            purpose="compression",
        ))

        assert result.success is True
        assert result.payload_text == "compressed summary"
        # No commit or finalize should have happened
        assert svc.committed == []
        assert svc.finalized == []
        # request_turn was called with background_turn=True
        assert len(svc.calls) == 1
        assert svc.calls[0][3] is True  # background_turn
        assert svc.calls[0][4] == "compression"  # purpose

    def test_background_stream_done_skips_finalize(self) -> None:
        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            result_queue.put({"type": "stream_chunk", "chunk": "sum"})
            result_queue.put({"type": "stream_chunk", "chunk": "mary"})
            result_queue.put({
                "type": "stream_done",
                "provider": ProviderName.OPENAI,
                "text": "summary",
                "token_count": 10,
            })

        svc = FakeConversationService(produce)
        executor = EngineTurnExecutor(svc, _cfg, _orch)
        # Stream callback should still fire (bridge-level), but no transcript commit
        seen_chunks: list[str] = []
        executor.set_stream_callback(lambda p, t, chunk: seen_chunks.append(chunk))
        result = executor(TurnRequest(
            provider="openai",
            turn_number=2,
            background_turn=True,
            purpose="analysis",
        ))

        assert result.success is True
        assert result.payload_text == "summary"
        assert svc.finalized == []
        assert svc.committed == []
        # Stream callback still fires at bridge level
        assert seen_chunks == ["sum", "mary"]

    def test_normal_turn_still_commits(self) -> None:
        """Verify normal turns are unaffected by the background_turn plumbing."""
        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            result_queue.put({
                "type": "result",
                "provider": ProviderName.OPENAI,
                "text": "normal output",
                "token_count": 20,
            })

        svc = FakeConversationService(produce)
        executor = EngineTurnExecutor(svc, _cfg, _orch)
        result = executor(TurnRequest(provider="openai", turn_number=1))

        assert result.success is True
        assert result.payload_text == "normal output"
        assert svc.committed == [(ProviderName.OPENAI, "normal output", 20)]
        assert len(svc.calls) == 1
        assert svc.calls[0][3] is False  # background_turn=False


# ── Sprint a23: UsageSnapshot and telemetry passthrough ──────────────────────


class TestTelemetryExpansion:
    def test_successful_turn_populates_output_tokens_and_model_id(self) -> None:
        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            result_queue.put({
                "type": "result",
                "provider": ProviderName.OPENAI,
                "text": "response",
                "token_count": 42,
            })

        svc = FakeConversationService(produce)
        executor = EngineTurnExecutor(svc, _cfg, _orch)
        result = executor(TurnRequest(provider="openai", turn_number=1))

        assert result.success is True
        assert result.metrics is not None
        assert result.metrics.output_tokens == 42
        assert result.metrics.token_count == 42  # backward compat preserved
        assert result.metrics.model_id is not None  # resolved from config

    def test_usage_snapshot_is_frozen(self) -> None:
        from services.engine_bridge import UsageSnapshot
        u = UsageSnapshot(input_tokens=10, output_tokens=20, total_tokens=30)
        with pytest.raises(AttributeError):
            u.input_tokens = 99  # type: ignore[misc]

    def test_usage_snapshot_defaults_to_none(self) -> None:
        from services.engine_bridge import UsageSnapshot
        u = UsageSnapshot()
        assert u.input_tokens is None
        assert u.output_tokens is None
        assert u.total_tokens is None


    def test_bridge_stop_phrase_requires_consensus_tracker(self) -> None:
        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            result_queue.put({
                "type": "result",
                "provider": ProviderName.OPENAI,
                "text": "[[STOP]] done",
                "token_count": 9,
            })

        svc = FakeConversationService(produce)
        seen: list[tuple[str, bool]] = []
        executor = EngineTurnExecutor(
            svc, _cfg, _orch,
            consensus_tracker=lambda provider, detected: seen.append((provider, detected)) or False,
        )
        result = executor(TurnRequest(provider="openai", turn_number=5))

        assert result.success is True
        assert result.halt_reason is None
        assert result.stop_phrase_detected is True
        assert seen == [("openai", True)]

    def test_bridge_stop_phrase_halts_when_consensus_tracker_confirms(self) -> None:
        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            result_queue.put({
                "type": "result",
                "provider": ProviderName.OPENAI,
                "text": "prefix [[STOP]] done",
                "token_count": 9,
            })

        svc = FakeConversationService(produce)
        executor = EngineTurnExecutor(
            svc, _cfg, _orch,
            consensus_tracker=lambda provider, detected: True,
        )
        result = executor(TurnRequest(provider="openai", turn_number=5))

        assert result.success is True
        assert result.halt_reason == StopReason.COMPLETED
        assert result.stop_phrase_detected is True

class TestDynamicPromptResolution:
    def test_request_config_resolves_provider_prompt_and_objective_without_mutating_source(self) -> None:
        cfg = ProgramSettings(
            openai_key=SecretStr("sk-test"),
            objective="Today is {{date}} on {{os}}.",
            openai_system_prompt="Clipboard: {{clipboard}}",
            anthropic_system_prompt="Claude static",
            gemini_system_prompt="Gemini static",
        )

        resolved = resolve_prompt_config_for_request(
            cfg,
            ProviderName.OPENAI,
            clipboard_text="captured text",
        )

        assert resolved is not cfg
        assert resolved.objective != cfg.objective
        assert "{{date}}" not in resolved.objective
        assert "{{os}}" not in resolved.objective
        assert resolved.openai_system_prompt == "Clipboard: captured text"
        assert resolved.anthropic_system_prompt == cfg.anthropic_system_prompt
        assert resolved.gemini_system_prompt == cfg.gemini_system_prompt
        assert cfg.openai_system_prompt == "Clipboard: {{clipboard}}"
        assert cfg.objective == "Today is {{date}} on {{os}}."

    def test_executor_passes_resolved_config_into_request_turn(self) -> None:
        def produce(result_queue: queue.Queue[WorkerMessage]) -> None:
            result_queue.put({
                "type": "result",
                "provider": ProviderName.OPENAI,
                "text": "ok",
                "token_count": 1,
            })

        cfg = ProgramSettings(
            openai_key=SecretStr("sk-test"),
            objective="Objective {{clipboard}}",
            openai_system_prompt="System {{clipboard}}",
        )
        svc = FakeConversationService(produce)
        executor = EngineTurnExecutor(
            svc,
            lambda: cfg,
            _orch,
            clipboard_text_getter=lambda: "snapshot",
        )

        result = executor(TurnRequest(provider="openai", turn_number=1))

        assert result.success is True
        assert len(svc.calls) == 1
        request_cfg = svc.calls[0][1]
        assert request_cfg is not cfg
        assert request_cfg.objective == "Objective snapshot"
        assert request_cfg.openai_system_prompt == "System snapshot"
        assert cfg.objective == "Objective {{clipboard}}"
        assert cfg.openai_system_prompt == "System {{clipboard}}"
