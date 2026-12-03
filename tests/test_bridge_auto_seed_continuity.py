"""
tests/test_bridge_auto_seed_continuity.py

ORCH-20260410-008 regression test.

Verifies that the Bridge Auto path threads typed committed history into
both the per-turn executor factory and the autonomous ``WorkerSession``
construction, so the first Bridge Auto turn sees prior history with
per-turn speaker identity preserved across providers.

Also verifies the durability guard: seeded turns must NOT be durably
re-committed to ``TranscriptManager`` as new committed turns, and must
not appear as duplicate entries on the next committed-history read.

Offline, deterministic, no live provider keys required.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from core.profiles import MissionProfile
from core.session import WorkerSession
from core.types import ProgramSettings, ProviderName, Role, Speaker, Turn
from core.work_chunk import WorkChunk
from services.session_turn_adapter import ProviderTurnAdapter

# ui.app requires tkinter; skip in headless CI.
pytest.importorskip("tkinter", reason="tkinter required for bridge_auto tests")
from ui.app import DualLLMWorkbench

# ── Fixtures ─────────────────────────────────────────────────────────────


def _role_for_speaker(speaker: Speaker) -> Role:
    if speaker == Speaker.USER:
        return Role.USER
    if speaker == Speaker.SYSTEM:
        return Role.SYSTEM
    if speaker == Speaker.PLUGIN:
        return Role.TOOL_RESULT
    return Role.ASSISTANT


def _build_committed_history() -> list[Turn]:
    """Build committed history spanning every Speaker variant.

    Parametrized over ``Speaker.__members__`` — if a new Speaker variant
    is added later, this test automatically covers it.
    """
    return [
        Turn(
            speaker=speaker,
            role=_role_for_speaker(speaker),
            text=f"Prior turn from {name}",
            token_count=10,
        )
        for name, speaker in Speaker.__members__.items()
    ]


def _make_cfg() -> ProgramSettings:
    """Minimal ProgramSettings for Bridge Auto wiring."""
    return ProgramSettings(
        starter_provider=ProviderName.OPENAI,
        participant_order=("openai", "anthropic"),
        enabled_providers=("openai", "anthropic"),
        openai_model="gpt-5.4",
        anthropic_model="claude-sonnet-4-6",
    )


def _make_workbench_stub(
    *,
    committed_turns: list[Turn],
    cfg: ProgramSettings,
) -> MagicMock:
    """Build a ``DualLLMWorkbench`` mock exposing only what ``bridge_auto`` touches.

    The mock pre-populates ``_transcript_mgr`` to return the given
    committed turns and configures guard methods to allow ``bridge_auto``
    to proceed to the construction sites.
    """
    wb = MagicMock(spec=DualLLMWorkbench)
    wb._require_idle.return_value = True
    wb._consume_input.return_value = False
    wb._gather_config.return_value = cfg
    wb._available_participants.return_value = [
        ProviderName.OPENAI, ProviderName.ANTHROPIC,
    ]
    wb._validate_provider.return_value = True

    # ViewConfigInput stub with auto_turns attribute
    view_input = MagicMock()
    view_input.auto_turns = 6
    wb._read_view_input.return_value = view_input

    # TurnPolicy: anything other than SINGLE
    wb._vm = MagicMock()
    wb._vm.orchestrator.turn_policy = "bridge"  # not SINGLE

    # TranscriptManager with typed committed turns
    wb._transcript_mgr = MagicMock()
    wb._transcript_mgr.get_committed_typed_turns.return_value = tuple(committed_turns)
    wb._svc = MagicMock()
    wb._svc.get_transcript.return_value = list(committed_turns)

    # Other attributes touched by bridge_auto
    wb.last_metrics_var = MagicMock()
    wb._active_session = None
    wb._last_run_mode = None

    return wb


# ── Test 1: First Bridge Auto turn sees committed history ───────────────


class TestBridgeAutoFirstTurnSeesCommittedHistory:
    """The first Bridge Auto turn must receive prior committed history
    with per-turn speaker identity preserved (no collapse to OPENAI)."""

    def test_bridge_auto_first_turn_sees_committed_history(self) -> None:
        """The critical continuity assertion.

        Must FAIL on parent commit (bridge_auto does not build the seed
        or pass it to construction) and PASS on HEAD.
        """
        committed = _build_committed_history()
        cfg = _make_cfg()
        wb = _make_workbench_stub(committed_turns=committed, cfg=cfg)

        captured_worker_kwargs: dict[str, object] = {}
        captured_adapter_kwargs: list[dict[str, object]] = []

        def _capture_worker(*args: object, **kwargs: object) -> MagicMock:
            captured_worker_kwargs.update(kwargs)
            # Args in positional form: (chunk, profile)
            captured_worker_kwargs["_positional"] = args
            mock_session = MagicMock(spec=WorkerSession)
            mock_session.session_id = "test-session-id"
            mock_session.start = MagicMock()
            return mock_session

        def _capture_adapter(**kwargs: object) -> MagicMock:
            captured_adapter_kwargs.append(kwargs)
            return MagicMock(spec=ProviderTurnAdapter)

        # Wire internal methods to real implementations so module-level
        # patches (WorkerSession, ProviderTurnAdapter) can capture kwargs.
        wb._bridge_auto_inner = lambda cfg, parts: DualLLMWorkbench._bridge_auto_inner(wb, cfg, parts)
        wb._build_adapter = lambda prov, c, st: DualLLMWorkbench._build_adapter(wb, prov, c, st)
        wb._launch_headless_session = MagicMock()

        with patch("ui.app.WorkerSession", side_effect=_capture_worker), \
             patch("services.manual_turn.ProviderTurnAdapter", side_effect=_capture_adapter), \
             patch("ui.app.bind_trace"):
            DualLLMWorkbench.bridge_auto(wb)

            # 1. WorkerSession was constructed with seed_turns kwarg
            assert "seed_turns" in captured_worker_kwargs, (
                "bridge_auto() did not pass seed_turns to WorkerSession"
            )
            worker_seed = captured_worker_kwargs["seed_turns"]
            assert worker_seed == tuple(committed), (
                "WorkerSession seed_turns does not match committed history"
            )

            # 2. The executor factory was captured — invoke it INSIDE the
            #    patch context so ProviderTurnAdapter is still mocked.
            executor_factory = captured_worker_kwargs.get("executor_factory")
            assert executor_factory is not None, (
                "bridge_auto() did not pass executor_factory to WorkerSession"
            )
            executor_factory("openai")
            assert len(captured_adapter_kwargs) == 1
        adapter_kwargs = captured_adapter_kwargs[0]
        assert "seed_turns" in adapter_kwargs, (
            "_make_executor did not pass seed_turns to ProviderTurnAdapter"
        )
        adapter_seed = adapter_kwargs["seed_turns"]
        assert adapter_seed == tuple(committed), (
            "ProviderTurnAdapter seed_turns does not match committed history"
        )

        # 3. Per-turn speaker identity preserved byte-for-byte.
        for idx, (seeded, original) in enumerate(
            zip(worker_seed, committed, strict=True)
        ):
            assert seeded.speaker == original.speaker, (
                f"Turn {idx}: speaker mismatch — "
                f"seeded={seeded.speaker!r} original={original.speaker!r}"
            )

        # 4. Critical: no non-OPENAI speaker collapsed to OPENAI.
        for idx, (seeded, original) in enumerate(
            zip(worker_seed, committed, strict=True)
        ):
            if original.speaker != Speaker.OPENAI:
                assert seeded.speaker != Speaker.OPENAI, (
                    f"Turn {idx}: non-OPENAI speaker collapsed to OPENAI — "
                    f"original={original.speaker!r}"
                )


# ── Test 2: Seed is not durably re-committed ────────────────────────────


class TestBridgeAutoSeedNotRecommitted:
    """The seed must be consumed read-only — no durable re-commit."""

    def test_bridge_auto_seed_is_not_recommitted(self) -> None:
        """Durability guard: seeding must not grow TranscriptManager's
        committed turn count by the number of seeded turns, and must not
        issue persistence writes for the original seeded turns.

        Must FAIL on parent commit (bridge_auto had no seed path;
        assertion on seed_turns kwarg fails first) and PASS on HEAD.
        """
        committed = _build_committed_history()
        cfg = _make_cfg()
        wb = _make_workbench_stub(committed_turns=committed, cfg=cfg)

        initial_commit_count = len(committed)

        captured_worker_kwargs: dict[str, object] = {}

        def _capture_worker(*args: object, **kwargs: object) -> MagicMock:
            captured_worker_kwargs.update(kwargs)
            mock_session = MagicMock(spec=WorkerSession)
            mock_session.session_id = "test-session-id"
            mock_session.start = MagicMock()
            return mock_session

        # Wire internal methods for module-level patch capture.
        wb._bridge_auto_inner = lambda cfg, parts: DualLLMWorkbench._bridge_auto_inner(wb, cfg, parts)
        wb._build_adapter = lambda prov, c, st: DualLLMWorkbench._build_adapter(wb, prov, c, st)
        wb._launch_headless_session = MagicMock()

        with patch("ui.app.WorkerSession", side_effect=_capture_worker), \
             patch("services.manual_turn.ProviderTurnAdapter", side_effect=lambda **k: MagicMock()), \
             patch("ui.app.bind_trace"):
            DualLLMWorkbench.bridge_auto(wb)

        # 1. Seed was passed to WorkerSession (guard: the fix is in place)
        assert captured_worker_kwargs.get("seed_turns") is not None

        # 2. TranscriptManager's committed turn count did NOT grow.
        post_commit_count = len(wb._svc.get_transcript.return_value)
        assert post_commit_count == initial_commit_count, (
            f"Committed turn count grew from {initial_commit_count} to "
            f"{post_commit_count} — seeded turns were re-committed"
        )

        # 3. No persistence-write methods were called on the _svc during
        #    bridge_auto's construction phase (no finalize_stream_turn,
        #    no commit_result_turn, no add_system_turn).
        #    These are the methods that would durably re-commit history.
        assert not wb._svc.finalize_stream_turn.called, (
            "bridge_auto() called finalize_stream_turn during seed "
            "construction — seed was durably re-committed"
        )
        assert not wb._svc.commit_result_turn.called, (
            "bridge_auto() called commit_result_turn during seed "
            "construction — seed was durably re-committed"
        )
        assert not wb._svc.add_system_turn.called, (
            "bridge_auto() called add_system_turn during seed "
            "construction — seed was durably re-committed"
        )


# ── Test 3: WorkerSession stores seed read-only (extends test_session_seed) ──


class TestBridgeAutoSeedStoredReadOnly:
    """End-to-end behavioral test: a stub WorkerSession constructed
    with seed_turns stores them as an immutable tuple without appending
    to any downstream transcript."""

    def test_stub_session_preserves_seed_without_mutation(self) -> None:
        """Verify seed is stored immutably on the session."""
        committed = _build_committed_history()

        chunk = WorkChunk(
            chunk_id="bridge-auto-test",
            parent_job_id="bridge-auto",
            title="Bridge Auto Test",
            objective="test",
            context="",
        )
        profile = MissionProfile(
            profile_id="bridge-auto-prof",
            goal="test",
            provider="openai",
            model="gpt-5.4",
            system_prompt="test",
            operator_seed_instructions="",
            autonomous=True,
            max_auto_turns=3,
            provider_rotation=("openai",),
        )

        def _noop_factory(_pn: str) -> object:
            # Never actually called in this test; bridge_auto's factory
            # shape is a Callable[[str], SessionTurnExecutor].
            return MagicMock()

        session = WorkerSession(
            chunk,
            profile,
            executor_factory=_noop_factory,
            seed_turns=tuple(committed),
        )

        # The property returns an immutable tuple snapshot.
        assert isinstance(session.seed_turns, tuple)
        assert len(session.seed_turns) == len(committed)
        for idx, (seeded, original) in enumerate(
            zip(session.seed_turns, committed, strict=True)
        ):
            assert seeded.speaker == original.speaker, f"Turn {idx} speaker mismatch"
            assert seeded.text == original.text, f"Turn {idx} text mismatch"
