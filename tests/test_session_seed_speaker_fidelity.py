"""
tests/test_session_seed_speaker_fidelity.py

ORCH-20260409-001 regression test.

Verifies that when ``WorkerSession`` is constructed with a typed
``seed_turns`` tuple containing mixed-speaker committed history, the
worker preserves per-turn speaker identity byte-for-byte.  No turn whose
original speaker was non-OPENAI is allowed to collapse to
``Speaker.OPENAI`` after seeding.

This test targets the continuity seam fix: manual-send now passes
committed history as typed ``Turn`` records directly, bypassing the
legacy ``_context_to_turns()`` string-parsing path which defaulted every
unmarked assistant line to ``Speaker.OPENAI``.

Offline, deterministic, no live provider keys required.
"""
from __future__ import annotations

from core.profiles import MissionProfile
from core.session import WorkerSession
from core.types import Role, Speaker, Turn
from core.work_chunk import WorkChunk


def _make_chunk() -> WorkChunk:
    return WorkChunk(
        chunk_id="test-chunk",
        parent_job_id="test-job",
        title="Test seed fidelity",
        objective="Test objective",
        context="",
    )


def _make_profile() -> MissionProfile:
    return MissionProfile(
        profile_id="test-profile",
        goal="Test goal",
        provider="openai",
        model="gpt-5.4",
        system_prompt="Test system",
        operator_seed_instructions="",
    )


def _role_for_speaker(speaker: Speaker) -> Role:
    """Map each Speaker to the most natural Role for test construction."""
    if speaker == Speaker.USER:
        return Role.USER
    if speaker == Speaker.SYSTEM:
        return Role.SYSTEM
    if speaker == Speaker.PLUGIN:
        return Role.TOOL_RESULT
    # OPENAI, ANTHROPIC, GEMINI, OLLAMA
    return Role.ASSISTANT


def _build_mixed_speaker_seed() -> tuple[Turn, ...]:
    """Build a tuple of committed Turn records covering every Speaker variant.

    Parametrized over Speaker.__members__ — not hardcoded.  If a new
    Speaker enum member is added, this test automatically covers it.
    """
    turns: list[Turn] = []
    for name, speaker in Speaker.__members__.items():
        turns.append(
            Turn(
                speaker=speaker,
                role=_role_for_speaker(speaker),
                text=f"Original turn from {name}",
                token_count=10,
            )
        )
    return tuple(turns)


class TestMixedSpeakerSeed:
    """The typed seed path must preserve per-turn speaker identity."""

    def test_mixed_speaker_seed_preserves_identity(self) -> None:
        """Every speaker variant round-trips through seed without collapse.

        Critical assertion: no turn whose original speaker was non-OPENAI
        is allowed to collapse to Speaker.OPENAI after seeding.

        This test MUST FAIL on the parent commit (where seed_turns does
        not exist) and PASS on HEAD after the fix lands.
        """
        original_turns = _build_mixed_speaker_seed()

        # Construct the session with the typed seed.  On parent commit
        # this raises TypeError because seed_turns kwarg doesn't exist.
        session = WorkerSession(
            _make_chunk(),
            _make_profile(),
            executor=None,  # stub mode — no provider calls
            seed_turns=original_turns,
        )

        # Inspect the worker's internal seeded state.
        seeded = session.seed_turns

        # Count must match exactly.
        assert len(seeded) == len(original_turns), (
            f"Seed count mismatch: seeded={len(seeded)} "
            f"original={len(original_turns)}"
        )

        # Per-turn speaker identity must match byte-for-byte.
        for idx, (seeded_turn, original_turn) in enumerate(
            zip(seeded, original_turns, strict=True)
        ):
            assert seeded_turn.speaker == original_turn.speaker, (
                f"Turn {idx}: speaker collapsed — "
                f"original={original_turn.speaker!r} "
                f"seeded={seeded_turn.speaker!r}"
            )

        # Critical assertion: NO non-OPENAI speaker collapsed to OPENAI.
        for idx, (seeded_turn, original_turn) in enumerate(
            zip(seeded, original_turns, strict=True)
        ):
            if original_turn.speaker != Speaker.OPENAI:
                assert seeded_turn.speaker != Speaker.OPENAI, (
                    f"Turn {idx}: non-OPENAI speaker collapsed to "
                    f"Speaker.OPENAI — original={original_turn.speaker!r}"
                )

    def test_seed_turns_is_immutable_tuple(self) -> None:
        """The exposed seed must be an immutable tuple snapshot."""
        original = _build_mixed_speaker_seed()
        session = WorkerSession(
            _make_chunk(),
            _make_profile(),
            executor=None,
            seed_turns=original,
        )
        assert isinstance(session.seed_turns, tuple)

    def test_seed_turns_default_is_empty_tuple(self) -> None:
        """Omitting seed_turns yields an empty tuple, not None."""
        session = WorkerSession(
            _make_chunk(),
            _make_profile(),
            executor=None,
        )
        assert session.seed_turns == ()

    def test_all_speakers_covered_by_enum_iteration(self) -> None:
        """Guard: ensure we're actually iterating every Speaker variant."""
        seed = _build_mixed_speaker_seed()
        seen_speakers = {turn.speaker for turn in seed}
        assert seen_speakers == set(Speaker.__members__.values())
