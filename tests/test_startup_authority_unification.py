"""
tests/test_startup_authority_unification.py

ORCH-20260411-012 regression test.

Verifies that manual-send and Bridge Auto share a single adapter
construction site (_build_adapter) and a single session-launch seam
(_launch_headless_session).  Both paths must produce equivalent
ProviderTurnAdapter kwargs and thread seed_turns identically.

Also verifies that the unified _build_adapter preserves Phase 1a/1b
continuity behavior: seed_turns passed to both the adapter and the
WorkerSession must match the committed history exactly.

Offline, deterministic, no live provider keys required.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from core.session import WorkerSession
from core.types import ProgramSettings, ProviderName, Role, Speaker, Turn
from services.session_turn_adapter import ProviderTurnAdapter

# ui.app requires tkinter; skip in headless CI.
pytest.importorskip("tkinter", reason="tkinter required for startup authority tests")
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
    """Build committed history spanning every Speaker variant."""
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
    """Minimal ProgramSettings for wiring tests."""
    return ProgramSettings(
        starter_provider=ProviderName.OPENAI,
        participant_order=("openai", "anthropic"),
        enabled_providers=("openai", "anthropic"),
        openai_model="gpt-5.4",
        anthropic_model="claude-sonnet-4-6",
    )


def _make_manual_send_stub(
    *,
    committed_turns: list[Turn],
    cfg: ProgramSettings,
) -> MagicMock:
    """Build a DualLLMWorkbench mock for _start_session_send."""
    wb = MagicMock(spec=DualLLMWorkbench)
    wb._transcript_mgr = MagicMock()
    wb._transcript_mgr.get_committed_typed_turns.return_value = tuple(committed_turns)
    wb._svc = MagicMock()
    wb._svc.session_id = "test-session"
    wb._vm = MagicMock()
    wb._active_session = None
    wb._last_run_mode = None
    wb._shutdown_flag = False
    return wb


def _make_bridge_auto_stub(
    *,
    committed_turns: list[Turn],
    cfg: ProgramSettings,
) -> MagicMock:
    """Build a DualLLMWorkbench mock for bridge_auto."""
    wb = MagicMock(spec=DualLLMWorkbench)
    wb._require_idle.return_value = True
    wb._consume_input.return_value = False
    wb._gather_config.return_value = cfg
    wb._available_participants.return_value = [
        ProviderName.OPENAI, ProviderName.ANTHROPIC,
    ]
    wb._validate_provider.return_value = True

    view_input = MagicMock()
    view_input.auto_turns = 6
    wb._read_view_input.return_value = view_input

    wb._vm = MagicMock()
    wb._vm.orchestrator.turn_policy = "bridge"

    wb._transcript_mgr = MagicMock()
    wb._transcript_mgr.get_committed_typed_turns.return_value = tuple(committed_turns)
    wb._svc = MagicMock()
    wb._svc.session_id = "test-session"

    wb.last_metrics_var = MagicMock()
    wb._active_session = None
    wb._last_run_mode = None
    wb._shutdown_flag = False

    return wb


# ── Test 1: Both paths use _build_adapter ─────────────────────────────


class TestBuildAdapterIsShared:
    """Both manual-send and bridge-auto must delegate adapter construction
    to _build_adapter, eliminating duplicate ProviderTurnAdapter kwargs."""

    def test_manual_send_uses_build_adapter(self) -> None:
        """_start_session_send must call _build_adapter instead of
        constructing ProviderTurnAdapter directly."""
        committed = _build_committed_history()
        cfg = _make_cfg()
        wb = _make_manual_send_stub(committed_turns=committed, cfg=cfg)

        # Real _build_adapter and _launch_headless_session from the class
        wb._build_adapter = MagicMock(
            wraps=lambda prov, c, st: MagicMock(spec=ProviderTurnAdapter),
        )
        wb._launch_headless_session = MagicMock()

        with patch("ui.app.WorkerSession") as mock_ws, \
             patch("ui.app.bind_trace"):
            mock_ws.return_value = MagicMock(spec=WorkerSession)
            mock_ws.return_value.session_id = "test-id"
            DualLLMWorkbench._start_session_send(wb, ProviderName.OPENAI, cfg)

        wb._build_adapter.assert_called_once()
        args = wb._build_adapter.call_args
        assert args[0][0] == ProviderName.OPENAI  # provider
        assert args[0][2] == tuple(committed)  # seed_turns

    def test_bridge_auto_factory_uses_build_adapter(self) -> None:
        """bridge_auto's _make_executor closure must call _build_adapter
        instead of constructing ProviderTurnAdapter directly."""
        committed = _build_committed_history()
        cfg = _make_cfg()
        wb = _make_bridge_auto_stub(committed_turns=committed, cfg=cfg)

        build_adapter_calls: list[tuple] = []

        def _tracking_build_adapter(prov, c, st):
            build_adapter_calls.append((prov, c, st))
            return MagicMock(spec=ProviderTurnAdapter)

        wb._bridge_auto_inner = lambda cfg, parts: DualLLMWorkbench._bridge_auto_inner(wb, cfg, parts)
        wb._build_adapter = _tracking_build_adapter
        wb._launch_headless_session = MagicMock()

        captured_factory = None

        def _capture_ws(*args, **kwargs):
            nonlocal captured_factory
            captured_factory = kwargs.get("executor_factory")
            mock = MagicMock(spec=WorkerSession)
            mock.session_id = "test-id"
            return mock

        with patch("ui.app.WorkerSession", side_effect=_capture_ws), \
             patch("ui.app.bind_trace"):
            DualLLMWorkbench.bridge_auto(wb)

        # Invoke the factory to trigger _build_adapter
        assert captured_factory is not None, "bridge_auto did not pass executor_factory"
        captured_factory("openai")

        assert len(build_adapter_calls) == 1
        prov, _, st = build_adapter_calls[0]
        assert prov == ProviderName.OPENAI
        assert st == tuple(committed)


# ── Test 2: Both paths use _launch_headless_session ───────────────────


class TestLaunchHeadlessSessionIsShared:
    """Both manual-send and bridge-auto must delegate session start+poll
    to _launch_headless_session."""

    def test_manual_send_uses_launch_headless(self) -> None:
        committed = _build_committed_history()
        cfg = _make_cfg()
        wb = _make_manual_send_stub(committed_turns=committed, cfg=cfg)

        wb._build_adapter = MagicMock(
            return_value=MagicMock(spec=ProviderTurnAdapter),
        )
        wb._launch_headless_session = MagicMock()

        with patch("ui.app.WorkerSession") as mock_ws, \
             patch("ui.app.bind_trace"):
            mock_ws.return_value = MagicMock(spec=WorkerSession)
            DualLLMWorkbench._start_session_send(wb, ProviderName.OPENAI, cfg)

        wb._launch_headless_session.assert_called_once()
        kwargs = wb._launch_headless_session.call_args[1]
        assert kwargs["run_mode"] == "manual_provider"

    def test_bridge_auto_uses_launch_headless(self) -> None:
        committed = _build_committed_history()
        cfg = _make_cfg()
        wb = _make_bridge_auto_stub(committed_turns=committed, cfg=cfg)

        wb._bridge_auto_inner = lambda cfg, parts: DualLLMWorkbench._bridge_auto_inner(wb, cfg, parts)
        wb._build_adapter = MagicMock(
            return_value=MagicMock(spec=ProviderTurnAdapter),
        )
        wb._launch_headless_session = MagicMock()

        with patch("ui.app.WorkerSession") as mock_ws, \
             patch("ui.app.bind_trace"):
            mock_ws.return_value = MagicMock(spec=WorkerSession)
            mock_ws.return_value.session_id = "test-id"
            DualLLMWorkbench.bridge_auto(wb)

        wb._launch_headless_session.assert_called_once()
        kwargs = wb._launch_headless_session.call_args[1]
        assert kwargs["run_mode"] == "bridge_auto"


# ── Test 3: Continuity preserved through unified path ─────────────────


class TestContinuityPreservedThroughUnifiedPath:
    """The unified _build_adapter must preserve Phase 1a/1b continuity:
    seed_turns passed to both the adapter and the WorkerSession must
    match committed history with per-turn speaker identity intact."""

    def test_manual_send_seed_identity_through_build_adapter(self) -> None:
        """seed_turns through _build_adapter must preserve speaker identity."""
        committed = _build_committed_history()
        cfg = _make_cfg()
        wb = _make_manual_send_stub(committed_turns=committed, cfg=cfg)

        captured_adapter_kwargs: list[dict] = []
        captured_ws_kwargs: dict = {}

        def _capture_adapter(**kwargs):
            captured_adapter_kwargs.append(kwargs)
            return MagicMock(spec=ProviderTurnAdapter)

        def _capture_ws(*args, **kwargs):
            captured_ws_kwargs.update(kwargs)
            mock = MagicMock(spec=WorkerSession)
            mock.session_id = "test-id"
            return mock

        # Use real _build_adapter to verify it passes seed_turns through
        wb._build_adapter = lambda prov, c, st: DualLLMWorkbench._build_adapter(wb, prov, c, st)
        wb._launch_headless_session = MagicMock()

        with patch("services.manual_turn.ProviderTurnAdapter", side_effect=_capture_adapter), \
             patch("ui.app.WorkerSession", side_effect=_capture_ws), \
             patch("ui.app.bind_trace"):
            DualLLMWorkbench._start_session_send(wb, ProviderName.OPENAI, cfg)

        # Adapter received seed_turns
        assert len(captured_adapter_kwargs) == 1
        adapter_seed = captured_adapter_kwargs[0]["seed_turns"]
        assert adapter_seed == tuple(committed)

        # WorkerSession received seed_turns
        ws_seed = captured_ws_kwargs.get("seed_turns")
        assert ws_seed == tuple(committed)

        # Per-turn speaker identity preserved
        for idx, (seeded, original) in enumerate(
            zip(adapter_seed, committed, strict=True)
        ):
            assert seeded.speaker == original.speaker, (
                f"Turn {idx}: adapter seed speaker mismatch"
            )
            if original.speaker != Speaker.OPENAI:
                assert seeded.speaker != Speaker.OPENAI, (
                    f"Turn {idx}: non-OPENAI speaker collapsed in adapter seed"
                )

    def test_bridge_auto_seed_identity_through_build_adapter(self) -> None:
        """Bridge auto factory via _build_adapter preserves speaker identity."""
        committed = _build_committed_history()
        cfg = _make_cfg()
        wb = _make_bridge_auto_stub(committed_turns=committed, cfg=cfg)

        captured_adapter_kwargs: list[dict] = []
        captured_ws_kwargs: dict = {}

        def _capture_adapter(**kwargs):
            captured_adapter_kwargs.append(kwargs)
            return MagicMock(spec=ProviderTurnAdapter)

        def _capture_ws(*args, **kwargs):
            captured_ws_kwargs.update(kwargs)
            mock = MagicMock(spec=WorkerSession)
            mock.session_id = "test-id"
            return mock

        wb._bridge_auto_inner = lambda cfg, parts: DualLLMWorkbench._bridge_auto_inner(wb, cfg, parts)
        wb._build_adapter = lambda prov, c, st: DualLLMWorkbench._build_adapter(wb, prov, c, st)
        wb._launch_headless_session = MagicMock()

        with patch("services.manual_turn.ProviderTurnAdapter", side_effect=_capture_adapter), \
             patch("ui.app.WorkerSession", side_effect=_capture_ws), \
             patch("ui.app.bind_trace"):
            DualLLMWorkbench.bridge_auto(wb)

            # WorkerSession received seed_turns
            ws_seed = captured_ws_kwargs.get("seed_turns")
            assert ws_seed == tuple(committed)

            # Invoke factory INSIDE patch context so ProviderTurnAdapter
            # is still mocked when _build_adapter calls it.
            factory = captured_ws_kwargs.get("executor_factory")
            assert factory is not None
            factory("openai")

        # Adapter received seed_turns via _build_adapter
        assert len(captured_adapter_kwargs) == 1
        adapter_seed = captured_adapter_kwargs[0]["seed_turns"]
        assert adapter_seed == tuple(committed)

        # Per-turn speaker identity preserved
        for idx, (seeded, original) in enumerate(
            zip(adapter_seed, committed, strict=True)
        ):
            assert seeded.speaker == original.speaker, (
                f"Turn {idx}: factory adapter seed speaker mismatch"
            )
            if original.speaker != Speaker.OPENAI:
                assert seeded.speaker != Speaker.OPENAI, (
                    f"Turn {idx}: non-OPENAI speaker collapsed in factory adapter"
                )
