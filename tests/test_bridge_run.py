"""Native Auto planning and spend checks use no UI, network or persistent data."""
from dataclasses import replace

import pytest

from core.types import ProgramSettings, ProviderName, Role, SecretStr, SessionInfo, Speaker, Turn
from services.bridge_run import auto_turn_cost, ordered_bridge_participants, plan_bridge_auto

SESSION = SessionInfo("one", "same name", "selected goal", "created", "updated")
CONFIG = ProgramSettings(
    openai_key=SecretStr("test"), anthropic_key=SecretStr("test"), gemini_key=SecretStr("test")
)


def test_rotation_normalizes_without_changing_step_or_settings():
    cfg = replace(CONFIG, participant_order=("gemini", "ollama", "openai", "openai"),
                  starter_provider=ProviderName.OPENAI)
    assert ordered_bridge_participants(cfg) == (
        ProviderName.OPENAI, ProviderName.ANTHROPIC, ProviderName.GEMINI,
    )
    plan = plan_bridge_auto(cfg, SESSION, (), "new seed")
    assert plan.participants == ordered_bridge_participants(cfg)
    assert plan.session_id == SESSION.id
    assert plan.turn_limit == 6
    assert plan.stop_phrase == "[[STOP]]"
    assert cfg.participant_order == ("gemini", "ollama", "openai", "openai")


@pytest.mark.parametrize(("overrides", "error"), [
    ({"enabled_providers": ()}, "enable"),
    ({"starter_provider": ProviderName.OLLAMA}, "starter"),
    ({"enabled_providers": ("anthropic", "unknown")}, "unsupported"),
    ({"turn_policy": "critique"}, "Bridge policy"),
    ({"turn_policy": "single"}, "Bridge policy"),
    ({"max_bridge_turns": 0}, "1 to 50"),
    ({"max_bridge_turns": 51}, "1 to 50"),
    ({"max_bridge_turns": True}, "1 to 50"),
    ({"max_bridge_turns": 2.4}, "1 to 50"),
    ({"gemini_key": SecretStr(" ")}, "gemini"),
    ({"gemini_model": " "}, "gemini"),
    ({"max_spend_usd": float("nan")}, "spend"),
    ({"max_spend_usd": float("inf")}, "spend"),
    ({"max_spend_usd": -1}, "spend"),
    ({"max_spend_usd": 0}, "spend"),
    ({"max_spend_usd": 1, "gemini_model": "unknown"}, "pricing"),
    ({"enabled_providers": ("ollama",), "starter_provider": ProviderName.OLLAMA,
      "ollama_model": "local", "ollama_endpoint": "broken"}, "endpoint"),
])
def test_invalid_plan_rejects_before_ordinary_input(overrides, error):
    with pytest.raises(ValueError, match=f"(?i){error}"):
        plan_bridge_auto(replace(CONFIG, **overrides), SESSION, (), "unconsumed")


def test_no_session_empty_seed_and_mixed_sessions():
    turn = Turn(Speaker.USER, Role.USER, "seed", session_id=SESSION.id)
    with pytest.raises(ValueError, match="session"):
        plan_bridge_auto(CONFIG, None, (), "draft")
    with pytest.raises(ValueError, match="message"):
        plan_bridge_auto(CONFIG, SESSION, (), "  ")
    plan = plan_bridge_auto(CONFIG, SESSION, (turn,), "")
    assert plan.session_id == "one"
    with pytest.raises(ValueError, match="session"):
        plan_bridge_auto(CONFIG, replace(SESSION, id="two"), (turn,), "")


def test_preflight_reserves_context_for_in_run_turns():
    turn = Turn(Speaker.USER, Role.USER, "committed")
    cfg = replace(CONFIG, context_turns=198, max_bridge_turns=4)
    with pytest.raises(ValueError, match="200"):
        plan_bridge_auto(cfg, SESSION, (turn,) * 198, "")
    plan_bridge_auto(replace(cfg, max_bridge_turns=3), SESSION, (turn,) * 198, "")


def test_estimated_spend_requires_known_usage_and_prices():
    assert auto_turn_cost(ProviderName.OLLAMA, "local", None, None) == 0.0
    assert auto_turn_cost(ProviderName.OPENAI, "gpt-4o", 1000, 1000) == pytest.approx(.02)
    assert auto_turn_cost(ProviderName.OPENAI, "gpt-4o", None, 1) is None
    assert auto_turn_cost(ProviderName.OPENAI, "gpt-4o", -1, 1) is None
    assert auto_turn_cost(ProviderName.OPENAI, "missing", 1, 1) is None
    assert auto_turn_cost(ProviderName.OPENAI, "gpt-4o", 0, 0) == 0.0
    cfg = replace(CONFIG, max_spend_usd=0.25)
    for total in (0.25, 0.4, float("nan"), -0.5):
        with pytest.raises(ValueError, match="spend"):
            plan_bridge_auto(cfg, replace(SESSION, total_cost_usd=total), (), "draft")
    with pytest.raises(ValueError, match="spend"):
        plan_bridge_auto(cfg, SESSION, (), "draft", has_unpriced_turns=True)
    plan_bridge_auto(CONFIG, SESSION, (), "draft", has_unpriced_turns=True)


def test_worker_freezes_selected_history_including_latest_operator_draft():
    cfg = replace(CONFIG, context_turns=2)
    first = Turn(Speaker.USER, Role.USER, "outside context", session_id=SESSION.id)
    second = Turn(Speaker.GEMINI, Role.ASSISTANT, "within context", session_id=SESSION.id)
    draft = Turn(Speaker.USER, Role.USER, "accepted", session_id=SESSION.id)
    plan = plan_bridge_auto(cfg, SESSION, (first, second), draft.text)
    worker = plan.build_worker((first, second, draft))
    second.text = "changed after planning"
    assert [(t.speaker, t.text) for t in worker.seed_turns] == [
        (Speaker.GEMINI, "within context"), (Speaker.USER, "accepted"),
    ]
    with pytest.raises(ValueError, match="session"):
        plan.build_worker((replace(second, session_id="other"), draft))


def test_spend_preflight_uses_resolved_dispatch_model(monkeypatch):
    from services.session_turn_adapter import ProviderTurnAdapter

    cfg = replace(CONFIG, enabled_providers=("openai",), openai_model="alias", max_spend_usd=1)
    monkeypatch.setattr(ProviderTurnAdapter, "dispatch_model_id", property(lambda self: "gpt-4o"))
    assert plan_bridge_auto(cfg, SESSION, (), "draft").max_spend_usd == 1
    monkeypatch.setattr(ProviderTurnAdapter, "dispatch_model_id", property(lambda self: "unknown"))
    with pytest.raises(ValueError, match="pricing"):
        plan_bridge_auto(replace(cfg, openai_model="gpt-4o"), SESSION, (), "draft")
