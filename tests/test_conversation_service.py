"""tests/test_conversation_service.py — ConversationService unit tests."""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from core.types import (
    ProviderName,
    Role,
    Speaker,
    Turn,
)
from persistence.sqlite_store import SqliteStore
from services.conversation_service import MAX_TRANSCRIPT_MEMORY, ConversationService


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    s = SqliteStore(tmp_path / "test.db")
    s.open()
    yield s
    s.close()


@pytest.fixture
def svc(store: SqliteStore) -> ConversationService:
    return ConversationService(store)


class TestTranscriptManagement:
    def test_add_user_turn(self, svc: ConversationService, store: SqliteStore) -> None:
        svc.new_session("s")
        t = svc.add_user_turn("hello")
        assert t.speaker == Speaker.USER
        assert svc.get_transcript()[-1].text == "hello"

    def test_transcript_memory_cap(self, svc: ConversationService) -> None:
        svc.new_session("s")
        for i in range(MAX_TRANSCRIPT_MEMORY + 50):
            turn = Turn(speaker=Speaker.USER, role=Role.USER, text=f"msg{i}")
            svc._commit_turn(turn)
        assert len(svc.get_transcript()) == MAX_TRANSCRIPT_MEMORY

    def test_clear_transcript(self, svc: ConversationService, store: SqliteStore) -> None:
        svc.new_session("s")
        svc.add_user_turn("hi")
        svc.clear_transcript()
        assert svc.get_transcript() == []

    def test_load_session(self, svc: ConversationService, store: SqliteStore) -> None:
        sid = store.new_session("loaded")
        t = Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="cached", token_count=5)
        store.append_turn(sid, t)
        turns = svc.load_session(sid)
        assert len(turns) == 1
        assert turns[0].text == "cached"

    # -- Patch 2 (KERNEL-STAB-v1): continuity on large sessions -----------

    def test_load_session_large_returns_newest_tail(
        self, svc: ConversationService, store: SqliteStore,
    ) -> None:
        """After Patch 1 SQL fix, load_session on a session with more
        turns than the limit must populate the transcript with the
        newest tail, not the oldest rows."""
        sid = store.new_session("big")
        total = MAX_TRANSCRIPT_MEMORY + 100
        for i in range(total):
            store.append_turn(
                sid, Turn(speaker=Speaker.USER, role=Role.USER, text=f"turn-{i}"),
            )
        svc.load_session(sid)
        transcript = svc.get_transcript()
        assert len(transcript) <= MAX_TRANSCRIPT_MEMORY
        # First turn in the loaded transcript should be the oldest
        # within the newest window — NOT turn-0.
        assert transcript[0].text == "turn-100"
        # Last turn should be the absolute latest.
        assert transcript[-1].text == f"turn-{total - 1}"

    def test_seed_continuity_uses_newest_tail(
        self, svc: ConversationService, store: SqliteStore,
    ) -> None:
        """The continuity seed (get_transcript) must match the newest
        committed tail after reload — not the oldest rows."""
        sid = store.new_session("seed-test")
        total = MAX_TRANSCRIPT_MEMORY + 50
        for i in range(total):
            store.append_turn(
                sid, Turn(speaker=Speaker.USER, role=Role.USER, text=f"s-{i}"),
            )
        svc.load_session(sid)
        seed = tuple(svc.get_transcript())
        assert seed[-1].text == f"s-{total - 1}"
        assert seed[0].text == "s-50"


class TestBridgeLogic:
    def test_next_bridge_alternates(self, svc: ConversationService) -> None:
        svc.new_session("s")
        svc._commit_turn(Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="oai"))
        assert svc.next_bridge_provider(ProviderName.OPENAI) == ProviderName.ANTHROPIC

        svc._commit_turn(Turn(speaker=Speaker.ANTHROPIC, role=Role.ASSISTANT, text="ant"))
        assert svc.next_bridge_provider(ProviderName.OPENAI) == ProviderName.OPENAI

    def test_next_bridge_empty_returns_starter(self, svc: ConversationService) -> None:
        svc.new_session("s")
        assert svc.next_bridge_provider(ProviderName.ANTHROPIC) == ProviderName.ANTHROPIC


class TestStopPath:
    def test_stop_sets_event(self, svc: ConversationService) -> None:
        svc.stop()
        assert svc._stop_event.is_set()

    def test_close_waits_for_worker(self, svc: ConversationService) -> None:
        # Simulate a slow worker
        started = threading.Event()
        finished = threading.Event()

        def slow_work() -> None:
            started.set()
            time.sleep(0.1)
            finished.set()

        svc._busy = True
        svc._worker = threading.Thread(target=slow_work, daemon=True)
        svc._worker.start()
        started.wait(timeout=1.0)
        svc.close()
        assert finished.is_set()


class TestStreamFinalization:
    def test_finalize_stream_turn_commits(self, svc: ConversationService) -> None:
        svc.new_session("s")
        turn = svc.finalize_stream_turn(ProviderName.OPENAI, "streamed text", 20)
        assert turn.speaker == Speaker.OPENAI
        assert turn.token_count == 20
        assert svc.get_transcript()[-1].text == "streamed text"

    def test_commit_result_turn(self, svc: ConversationService) -> None:
        svc.new_session("s")
        turn = svc.commit_result_turn(ProviderName.ANTHROPIC, "result", 15)
        assert turn.speaker == Speaker.ANTHROPIC
        assert turn.token_count == 15


class TestPluginExecution:
    def test_run_plugins_word_count(self, svc: ConversationService) -> None:
        svc.new_session("s")
        svc._commit_turn(Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="one two three"))
        turns = svc.run_plugins(["word_count"], code_runner_enabled=False)
        assert len(turns) == 1
        assert "words=3" in turns[0].text

    def test_run_plugins_unknown_plugin_does_not_crash(self, svc: ConversationService) -> None:
        svc.new_session("s")
        turns = svc.run_plugins(["nonexistent_plugin_xyz"], code_runner_enabled=False)
        assert len(turns) == 1
        assert not any(t for t in turns if "raise" not in t.text.lower() and "error" not in t.text.lower())


# ─────────────────────────── orchestrator integration ────────────────────────

class TestOrchestratorIntegration:
    """Test conversation_service with OrchestratorConfig."""

    def test_critique_architect_gets_architect_cells(self, svc: ConversationService) -> None:
        from core.types import ProgramSettings
        from services.conversation_service import _resolve_cells_for_turn
        from services.orchestrator import OrchestratorConfig, TurnPolicy

        cfg = ProgramSettings()
        orch = OrchestratorConfig(
            turn_policy=TurnPolicy.CRITIQUE,
            starter_provider=ProviderName.OPENAI,
        )
        cells = _resolve_cells_for_turn(cfg, ProviderName.OPENAI, orch)
        assert "architect_role_v1" in cells

    def test_critique_critic_gets_critic_cells(self, svc: ConversationService) -> None:
        from core.types import ProgramSettings
        from services.conversation_service import _resolve_cells_for_turn
        from services.orchestrator import OrchestratorConfig, TurnPolicy

        cfg = ProgramSettings()
        orch = OrchestratorConfig(
            turn_policy=TurnPolicy.CRITIQUE,
            starter_provider=ProviderName.OPENAI,
        )
        cells = _resolve_cells_for_turn(cfg, ProviderName.ANTHROPIC, orch)
        assert "critique_role_v1" in cells

    def test_bridge_policy_uses_config_cells(self, svc: ConversationService) -> None:
        from core.types import ProgramSettings
        from services.conversation_service import _resolve_cells_for_turn
        from services.orchestrator import OrchestratorConfig, TurnPolicy

        cfg = ProgramSettings(active_memory_cells=["engineering_behavior_v1"])
        orch = OrchestratorConfig(turn_policy=TurnPolicy.BRIDGE)
        cells = _resolve_cells_for_turn(cfg, ProviderName.OPENAI, orch)
        assert cells == ["engineering_behavior_v1"]

    def test_none_orch_uses_config_cells(self, svc: ConversationService) -> None:
        from core.types import ProgramSettings
        from services.conversation_service import _resolve_cells_for_turn

        cfg = ProgramSettings(active_memory_cells=["atticus_identity_v1"])
        cells = _resolve_cells_for_turn(cfg, ProviderName.OPENAI, None)
        assert cells == ["atticus_identity_v1"]

    def test_critique_roles_are_different(self, svc: ConversationService) -> None:
        from core.types import ProgramSettings
        from services.conversation_service import _resolve_cells_for_turn
        from services.orchestrator import OrchestratorConfig, TurnPolicy

        cfg = ProgramSettings()
        orch = OrchestratorConfig(
            turn_policy=TurnPolicy.CRITIQUE,
            starter_provider=ProviderName.OPENAI,
        )
        architect_cells = _resolve_cells_for_turn(cfg, ProviderName.OPENAI, orch)
        critic_cells = _resolve_cells_for_turn(cfg, ProviderName.ANTHROPIC, orch)
        assert set(architect_cells) != set(critic_cells)


# ── Sprint a23: apply_transcript_mutation ────────────────────────────────────


class TestTranscriptMutation:
    def test_basic_mutation_replaces_middle_turns(self, svc: ConversationService) -> None:
        svc.new_session("s")
        for i in range(10):
            svc.add_user_turn(f"turn-{i}")

        result = svc.apply_transcript_mutation(
            summary_text="compressed",
            preserve_prefix_turns=2,
            preserve_suffix_turns=3,
        )

        assert result is True
        transcript = svc.get_transcript()
        # 2 prefix + 1 summary + 3 suffix = 6
        assert len(transcript) == 6
        assert transcript[0].text == "turn-0"
        assert transcript[1].text == "turn-1"
        assert "[compression]" in transcript[2].text.lower()
        assert "compressed" in transcript[2].text
        assert transcript[2].speaker == Speaker.SYSTEM
        assert transcript[3].text == "turn-7"
        assert transcript[4].text == "turn-8"
        assert transcript[5].text == "turn-9"

    def test_mutation_noop_when_range_empty(self, svc: ConversationService) -> None:
        svc.new_session("s")
        svc.add_user_turn("only one")

        result = svc.apply_transcript_mutation(
            summary_text="summary",
            preserve_prefix_turns=1,
            preserve_suffix_turns=1,
        )

        assert result is False
        assert len(svc.get_transcript()) == 1

    def test_mutation_noop_on_empty_transcript(self, svc: ConversationService) -> None:
        svc.new_session("s")
        result = svc.apply_transcript_mutation(summary_text="summary")
        assert result is False

    def test_mutation_with_zero_preserves(self, svc: ConversationService) -> None:
        svc.new_session("s")
        for i in range(5):
            svc.add_user_turn(f"turn-{i}")

        result = svc.apply_transcript_mutation(
            summary_text="everything compressed",
            preserve_prefix_turns=0,
            preserve_suffix_turns=0,
        )

        assert result is True
        transcript = svc.get_transcript()
        assert len(transcript) == 1
        assert "everything compressed" in transcript[0].text

    def test_mutation_preserves_all_suffix_when_oversized(self, svc: ConversationService) -> None:
        """When preserve_suffix_turns > total - prefix, no compressible range exists."""
        svc.new_session("s")
        for i in range(3):
            svc.add_user_turn(f"turn-{i}")

        result = svc.apply_transcript_mutation(
            summary_text="summary",
            preserve_prefix_turns=1,
            preserve_suffix_turns=100,  # exceeds remaining
        )

        assert result is False
        assert len(svc.get_transcript()) == 3

    def test_mutation_custom_reason(self, svc: ConversationService) -> None:
        svc.new_session("s")
        for i in range(5):
            svc.add_user_turn(f"turn-{i}")

        svc.apply_transcript_mutation(
            summary_text="analysis result",
            reason="analysis",
        )

        transcript = svc.get_transcript()
        assert "[analysis]" in transcript[0].text.lower()


# ─────────────────────────── Ollama service eligibility ────────────────────────


class TestOllamaServiceEligibility:
    """Regression: Ollama must be recognized by bridge rotation and plugin input."""

    def test_next_bridge_rotates_after_ollama(self, svc: ConversationService) -> None:
        svc.new_session("s")
        participants = [ProviderName.OLLAMA, ProviderName.OPENAI]
        svc._commit_turn(Turn(speaker=Speaker.OLLAMA, role=Role.ASSISTANT, text="ollama turn"))
        result = svc.next_bridge_provider(ProviderName.OLLAMA, participants)
        assert result == ProviderName.OPENAI

    def test_next_bridge_wraps_around_to_ollama(self, svc: ConversationService) -> None:
        svc.new_session("s")
        participants = [ProviderName.OPENAI, ProviderName.OLLAMA]
        svc._commit_turn(Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="openai turn"))
        result = svc.next_bridge_provider(ProviderName.OPENAI, participants)
        assert result == ProviderName.OLLAMA

    def test_run_plugins_finds_ollama_text(self, svc: ConversationService) -> None:
        svc.new_session("s")
        svc._commit_turn(Turn(speaker=Speaker.OLLAMA, role=Role.ASSISTANT, text="one two three four"))
        turns = svc.run_plugins(["word_count"], code_runner_enabled=False)
        assert len(turns) == 1
        assert "words=4" in turns[0].text
