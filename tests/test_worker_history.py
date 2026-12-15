"""Detached Worker content must never silently enter another provider's context."""
from dataclasses import replace
from unittest.mock import MagicMock, patch

import pytest

from core.types import ProgramSettings, ProviderName, Role, SecretStr, SessionInfo, Speaker, Turn
from persistence.sqlite_store import SqliteStore
from services.bridge_run import plan_bridge_auto
from services.conversation_service import ConversationService
from services.manual_turn import build_turn_adapter
from services.transcript_manager import TranscriptManager
from services.worker_plan import plan_worker

LOCAL = ProviderName.OLLAMA
CONFIG = ProgramSettings(enabled_providers=("ollama",), starter_provider=LOCAL,
                         ollama_model="test:latest", stream=False, context_turns=2)
SESSION = SessionInfo("original", "Same", "parent task", "", "")
LEGACY = "Worker 0123456789ab · ollama/test:latest\nObjective: PRIVATE\n\nTurn 1\nUNSELECTED"
HIDDEN = Turn(Speaker.SYSTEM, Role.SYSTEM, LEGACY, visibility="internal")
NORMAL = Turn(Speaker.USER, Role.USER, "PUBLIC")
USEFUL = Turn(Speaker.SYSTEM, Role.SYSTEM, "USEFUL_CONTEXT", visibility="internal")


@pytest.mark.parametrize(("text", "visibility"), [
    (LEGACY, "internal"),
    (LEGACY, "user"),
    ("[worker:0123456789ab] UNSELECTED", "internal"),
    ("[from worker:0123456789ab] UNCERTAIN", "user"),
    ("Worker 0123456789ab · turn 1\n\nUNVERIFIED", "user"),
    ("Worker 0123456789ab\n\nTurn 1\nUNVERIFIED", "user"),
])
def test_ambiguous_history_remains_local_before_and_after_reopen(tmp_path, text, visibility):
    path = tmp_path / "test.db"
    with SqliteStore(path) as db:
        svc = ConversationService(db)
        sid = svc.new_session("Same")
        svc.add_user_turn(text)  # A user quoting the label remains a legitimate user turn.
        svc.add_system_turn(USEFUL.text, visibility="internal")
        svc.add_system_turn(text, visibility=visibility)
        live = TranscriptManager(svc).get_committed_typed_turns()
        assert len(svc.get_transcript()) == 3
        svc.close()
    with SqliteStore(path) as db:
        svc = ConversationService(db)
        assert len(svc.load_session(sid)) == 3
        replay = TranscriptManager(svc).get_committed_typed_turns()
        svc.close()
    for seed in (live, replay):
        assert [(t.speaker, t.text) for t in seed] == [(Speaker.USER, text), (Speaker.SYSTEM, USEFUL.text)]


@pytest.mark.parametrize("path", ["manual", "typed", "auto", "worker", "detached"])
def test_filter_before_short_window_and_actual_ollama_request(path):
    history = (NORMAL, USEFUL, HIDDEN)
    adapter = build_turn_adapter(LOCAL, CONFIG, history)
    if path == "auto":
        seed = plan_bridge_auto(CONFIG, SESSION, history, "").build_worker(history).seed_turns
    elif path in ("worker", "detached"):
        plan = plan_worker(CONFIG, SESSION, history, "new task", include_parent_history=path == "worker")
        seed = plan.build_worker().seed_turns
    else:
        seed = history
    with patch("providers.ollama_provider.httpx.post") as post:
        post.return_value.json.return_value = {
            "done": True, "done_reason": "stop", "message": {"content": "fixture reply"},
            "prompt_eval_count": 5, "eval_count": 3,
        }
        if path == "manual":
            adapter(system_prompt="system", transcript_context=(), objective="new task")
        else:
            adapter.execute_typed(history=seed, objective="new task")
    post.assert_called_once()
    wire = "\n".join(m["content"] for m in post.call_args.kwargs["json"]["messages"])
    assert "PRIVATE" not in wire and "UNSELECTED" not in wire
    for marker in (NORMAL.text, USEFUL.text):
        assert wire.count(marker) == (0 if path == "detached" else 1)
    if path in ("worker", "auto"):
        assert tuple(seed) == (NORMAL, USEFUL)


def test_hidden_turn_cannot_start_blank_auto_or_displace_draft():
    with pytest.raises(ValueError, match="message"):
        plan_bridge_auto(CONFIG, SESSION, (HIDDEN,), " ")
    plan = plan_bridge_auto(CONFIG, SESSION, (HIDDEN,), "new draft")
    with pytest.raises(ValueError):
        plan.build_worker((HIDDEN,))
    assert tuple(plan.build_worker((HIDDEN, NORMAL)).seed_turns) == (NORMAL,)


def test_unpriced_worker_does_not_block_local_only_bridge():
    cfg = replace(CONFIG, max_spend_usd=1.0)
    assert plan_bridge_auto(cfg, SESSION, (), "draft", has_unpriced_turns=True).participants == (LOCAL,)


@pytest.mark.parametrize("action", ["bridge_step", "bridge_auto"])
def test_tk_blank_bridge_rejects_private_only_context(tmp_path, action):
    pytest.importorskip("tkinter")
    from ui.app import DualLLMWorkbench

    with SqliteStore(tmp_path / "tk.db") as db:
        wb = MagicMock(spec=DualLLMWorkbench)
        wb._svc = ConversationService(db)
        wb._svc.new_session("Same")
        wb._svc.add_system_turn(LEGACY, visibility="internal")
        wb._transcript_mgr = TranscriptManager(wb._svc)
        wb._require_idle.return_value = True
        wb._gather_config.return_value = CONFIG
        wb._vm = MagicMock()
        wb._vm.orchestrator.turn_policy = CONFIG.turn_policy
        wb._consume_input.return_value = False
        wb._available_participants.return_value = [LOCAL]
        wb._validate_provider.return_value = True
        with patch("ui.app.messagebox.showwarning"), patch("ui.app.messagebox.showinfo"):
            getattr(DualLLMWorkbench, action)(wb)
            wb._start_session_send.assert_not_called()
            wb._bridge_auto_inner.assert_not_called()
            wb._svc.add_user_turn("new draft")
            getattr(DualLLMWorkbench, action)(wb)
        assert wb._start_session_send.call_count + wb._bridge_auto_inner.call_count == 1
        wb._svc.close()


def test_tk_unknown_worker_spend_gate_is_paid_and_finite_only(tmp_path):
    pytest.importorskip("tkinter")
    from ui.app import DualLLMWorkbench

    cfg = replace(CONFIG, max_spend_usd=1, openai_key=SecretStr("fixture"))
    with SqliteStore(tmp_path / "budget.db") as db, patch("ui.app.messagebox.showwarning"):
        wb = MagicMock(spec=DualLLMWorkbench)
        wb._store = db
        wb._svc = ConversationService(db)
        sid = wb._svc.new_session("Same")
        wb._svc.record_worker_usage(sid, run_id="fixture", turn_number=1, provider=ProviderName.OPENAI,
                                    model_id="gpt-4o", input_tokens=5, output_tokens=None, cost_usd=None,
                                    complete=False)
        assert DualLLMWorkbench._validate_provider(wb, LOCAL, cfg)
        assert DualLLMWorkbench._validate_provider(wb, ProviderName.OPENAI, replace(cfg, max_spend_usd=None))
        assert not DualLLMWorkbench._validate_provider(wb, ProviderName.OPENAI, cfg)
        wb._svc.close()


def test_tk_speech_uses_authorized_ranges_and_checks_finite_spend():
    pytest.importorskip("tkinter")
    from ui.app import DualLLMWorkbench, TranscriptTurnRange

    wb = MagicMock(spec=DualLLMWorkbench)
    wb._transcript_turn_ranges = [
        TranscriptTurnRange(0, Speaker.SYSTEM, "blocked", "UNSELECTED", False),
        TranscriptTurnRange(1, Speaker.USER, "visible", "public"),
    ]
    wb._set_transcript_highlight.side_effect = lambda rows: " ".join(r.speak_text for r in rows)
    assert DualLLMWorkbench._select_all_transcript_text(wb) == "public"
    wb._paid_tts = True
    wb._tts_service = MagicMock()
    wb._svc = MagicMock(session_id="fixture")
    wb._store = MagicMock()
    wb._store.has_unpriced_worker_turns.return_value = True
    wb._gather_config.return_value = replace(CONFIG, max_spend_usd=1)
    DualLLMWorkbench._dispatch_tts_text(wb, "public")
    wb._tts_service.speak_text.assert_not_called()
    wb._gather_config.return_value = replace(CONFIG, max_spend_usd=None)
    DualLLMWorkbench._dispatch_tts_text(wb, "public")
    wb._tts_service.speak_text.assert_called_once_with("public")


def test_tk_worker_cannot_continue_when_parent_or_budget_check_fails():
    pytest.importorskip("tkinter")
    from ui.worker_window import WorkerWindow

    view = MagicMock(spec=WorkerWindow)
    view._instruction_entry = MagicMock()
    view._session = MagicMock()
    view._can_continue = lambda: False
    WorkerWindow._on_send(view)
    view._session.send_instruction.assert_not_called()
    view._instruction_entry.delete.assert_not_called()
