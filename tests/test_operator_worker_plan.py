"""Offline launch validation and actual wire configuration for detached workers."""
from dataclasses import replace
from unittest.mock import Mock, patch

import pytest

from core.types import ProgramSettings, ProviderName, Role, SecretStr, SessionInfo, Speaker, Turn
from services.worker_plan import plan_worker

PARENT = SessionInfo("original-parent", "Same title", "parent objective", "", "")
CONFIG = ProgramSettings(openai_key=SecretStr("fixture"), openai_model="gpt-4o")
SEED = Turn(Speaker.ANTHROPIC, Role.ASSISTANT, "Earlier response", session_id=PARENT.id)


@pytest.mark.parametrize(("cfg", "parent", "objective", "kwargs", "error"), [
    (CONFIG, None, "worker", {}, "parent"),
    (CONFIG, PARENT, " ", {}, "objective"),
    (CONFIG, PARENT, "worker", {"provider": "invalid"}, "provider"),
    (CONFIG, PARENT, "worker", {"provider": "ollama"}, "enable"),
    (replace(CONFIG, openai_key=SecretStr("")), PARENT, "worker", {}, "connection"),
    (CONFIG, PARENT, "worker", {"model_id": " "}, "model"),
    (CONFIG, PARENT, "worker", {"turn_limit": False}, "limit"),
    (CONFIG, PARENT, "worker", {"turn_limit": 51}, "limit"),
    (replace(CONFIG, max_spend_usd=0), PARENT, "worker", {}, "spend"),
    (replace(CONFIG, max_spend_usd=float("nan")), PARENT, "worker", {}, "spend"),
    (replace(CONFIG, max_spend_usd=1), replace(PARENT, total_cost_usd=1), "worker", {}, "spend"),
    (replace(CONFIG, max_spend_usd=1), PARENT, "worker", {"has_unpriced_turns": True}, "spend"),
    (replace(CONFIG, max_spend_usd=1), PARENT, "worker", {"model_id": "unknown"}, "pricing"),
])
def test_preflight_rejects_invalid_launch(cfg, parent, objective, kwargs, error):
    with pytest.raises(ValueError, match=f"(?i){error}"):
        plan_worker(cfg, parent, (), objective, **kwargs)


def test_history_is_selected_copied_and_scoped_to_parent():
    turn = replace(SEED)
    history = (Turn(Speaker.USER, Role.USER, "outside selected window"), turn)
    default = plan_worker(CONFIG, PARENT, history, "new mission")
    plan = plan_worker(replace(CONFIG, context_turns=1), PARENT, history, "new mission",
                       include_parent_history=True)
    turn.text = "modified"
    with patch("services.worker_plan.WorkerSession") as constructor:
        default.build_worker()
        assert constructor.call_args.kwargs["seed_turns"] == ()
        plan.build_worker()
        assert constructor.call_args.kwargs["seed_turns"] == (SEED,)
    with pytest.raises(ValueError, match="parent"):
        plan_worker(CONFIG, PARENT, (replace(SEED, session_id="other"),), "goal",
                    include_parent_history=True)


def test_reject_overlong_seed_before_dispatch():
    with pytest.raises(ValueError, match="context"):
        plan_worker(replace(CONFIG, context_turns=200), PARENT, (SEED,) * 199, "goal",
                    turn_limit=2, include_parent_history=True)


@pytest.mark.parametrize(("override", "expected"), [(None, "gemma4:e2b"), ("my-local-tag", "my-local-tag")])
def test_actual_ollama_model_prompt_objective_and_context(override, expected):
    cfg = replace(CONFIG, enabled_providers=("ollama",), starter_provider=ProviderName.OLLAMA,
                  ollama_model="saved-label", provider_profiles=("ollama/gemma4-e2b",), stream=False,
                  ollama_system_prompt="operator's local system prompt", context_turns=3)
    plan = plan_worker(cfg, PARENT, (SEED,), "worker's own goal", model_id=override, include_parent_history=True)
    assert (plan.parent_id, plan.provider, plan.model_id) == (PARENT.id, ProviderName.OLLAMA, expected)
    with patch("services.worker_plan.WorkerSession") as constructor:
        plan.build_worker()
    chunk, profile = constructor.call_args.args
    assert chunk.parent_job_id == PARENT.id
    assert profile.multi_turn and not profile.autonomous and profile.model == expected
    adapter = constructor.call_args.kwargs["interactive_executor"]
    with patch("providers.ollama_provider.httpx.post") as post:
        post.return_value = Mock()
        post.return_value.json.return_value = {
            "done": True, "done_reason": "stop", "message": {"content": "reply"},
            "prompt_eval_count": 12, "eval_count": 3,
        }
        result = adapter.execute_typed(history=constructor.call_args.kwargs["seed_turns"], objective=chunk.objective)
    wire = post.call_args.kwargs["json"]
    assert wire["model"] == result.model_id == expected and result.complete
    assert "operator's local system prompt" in wire["messages"][0]["content"]
    assert "worker's own goal" in wire["messages"][0]["content"]
    assert wire["messages"][1]["content"] == "[anthropic] Earlier response"
    assert cfg.ollama_model == "saved-label"
