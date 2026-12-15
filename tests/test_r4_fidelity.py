"""Verify Worker passages in the final provider requests, including after SQLite reload."""
import json
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from core.types import ProgramSettings, ProviderName, SecretStr
from core.worker_delivery import WorkerDelivery, WorkerIdentity
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.manual_turn import build_turn_adapter
from services.transcript_manager import TranscriptManager

PASSAGE = "  \t🌲 café\r\n漢字\n\n\tend\r\n \t "
NOTE = "[Worker safety] ordinary checklist"


def _export(svc):
    owner = WorkerIdentity(svc.session_id, "run", "chunk", "ollama", "local", "PRIVATE_GOAL")
    source = "PRIVATE_LEFT" + PASSAGE + "PRIVATE_RIGHT"
    assert svc.record_worker_usage(
        owner.parent_id, run_id=owner.run_id, turn_number=1, provider=ProviderName.OLLAMA,
        model_id=owner.model_id, input_tokens=4, output_tokens=2, cost_usd=0.0, complete=True,
        owner=owner, source=source,
    )
    start = len("PRIVATE_LEFT")
    proof = WorkerDelivery(owner, (source,), 1, (start, start + len(PASSAGE)))
    key, text = proof.render()
    assert svc.handoff_worker_output(
        owner.parent_id, run_id=owner.run_id, handoff_id=key, text=text, internal=False, delivery=proof,
    )
    assert text.endswith(PASSAGE)
    return text


def _request(provider, history, stream):
    key = SecretStr("fixture")
    cfg = ProgramSettings(openai_key=key, anthropic_key=key, gemini_key=key,
                          ollama_model="local", stream=stream)
    with (patch("providers.openai_provider.OpenAI") as openai,
          patch("providers.anthropic_provider.anthropic.Anthropic") as anthropic,
          patch("providers.gemini_provider.genai.Client") as google,
          patch("providers.ollama_provider.httpx.post") as post,
          patch("providers.ollama_provider.httpx.stream") as http):
        choice = NS(message=NS(content="ok"), delta=NS(content="ok"), finish_reason="stop")
        response = NS(choices=[choice], usage=NS(prompt_tokens=4, completion_tokens=2))
        create = openai.return_value.chat.completions.create
        create.return_value = [response] if stream else response
        messages = anthropic.return_value.messages
        messages.create.return_value = NS(content=[NS(type="text", text="ok")], stop_reason="end_turn",
                                          usage=NS(input_tokens=4, output_tokens=2))
        context = messages.stream.return_value.__enter__.return_value
        context.text_stream = ["ok"]
        context.get_final_message.return_value = messages.create.return_value
        models = google.return_value.models
        reply = NS(text="ok", candidates=[NS(finish_reason="STOP")],
                   usage_metadata=NS(prompt_token_count=4, candidates_token_count=2))
        models.generate_content.return_value = reply
        models.generate_content_stream.return_value = [reply]
        body = {"message": {"content": "ok"}, "done": True, "done_reason": "stop",
                "prompt_eval_count": 4, "eval_count": 2}
        post.return_value.json.return_value = body
        http.return_value.__enter__.return_value.iter_lines.return_value = [json.dumps(body)]
        result = build_turn_adapter(provider, cfg, ()).execute_typed(history=history, objective="continue")
        assert result.success and result.complete
        transport = {
            ProviderName.OPENAI: create,
            ProviderName.ANTHROPIC: messages.stream if stream else messages.create,
            ProviderName.GEMINI: models.generate_content_stream if stream else models.generate_content,
            ProviderName.OLLAMA: http if stream else post,
        }[provider]
        transport.assert_called_once()
        request = transport.call_args.kwargs
        if provider == ProviderName.GEMINI:
            return [part["text"] for msg in request["contents"] for part in msg["parts"]]
        return [msg["content"] for msg in request.get("json", request)["messages"]]


@pytest.mark.parametrize("provider", list(ProviderName))
@pytest.mark.parametrize("stream", [False, True], ids=["sync", "stream"])
@pytest.mark.parametrize("reopen", [False, True], ids=["immediate", "reopened"])
def test_exact_worker_excerpt_in_provider_request(tmp_path, provider, stream, reopen):
    path = tmp_path / "fidelity.db"
    with SqliteStore(path) as db:
        svc = ConversationService(db)
        sid = svc.new_session("Example")
        svc.add_system_turn("[worker:old] PRIVATE_OLD", visibility="internal")
        exported = _export(svc)
        svc.add_user_turn("ordinary draft")
        if not reopen:
            parts = _request(provider, TranscriptManager(svc).get_committed_typed_turns(), stream)
        svc.close()
    if reopen:
        with SqliteStore(path) as db:
            svc = ConversationService(db)
            svc.load_session(sid)
            parts = _request(provider, TranscriptManager(svc).get_committed_typed_turns(), stream)
            svc.close()
    assert sum(text.count(exported) for text in parts) == 1
    assert sum(text.count(PASSAGE) for text in parts) == 1
    assert any("ordinary draft" in text for text in parts)
    assert all("PRIVATE_" not in text for text in parts)


@pytest.mark.parametrize("reopen", [False, True])
def test_unrelated_worker_topic_survives_but_uncertain_history_stays_local(tmp_path, reopen):
    path = tmp_path / "subjects.db"
    labels = ["[worker:old]", "[from worker:old]", "[worker]", "[Worker 0123456789ab]",
              "[worker id:legacy]", "[Worker task-12]", "Worker old · model", "Worker old\n\nTurn 1"]
    with SqliteStore(path) as db:
        svc = ConversationService(db)
        sid = svc.new_session("Example")
        svc.add_system_turn(NOTE, visibility="internal")
        for label in labels:
            svc.add_system_turn(label + " PRIVATE_OLD", visibility="internal")
        if not reopen:
            seed = TranscriptManager(svc).get_committed_typed_turns()
        svc.close()
    if reopen:
        with SqliteStore(path) as db:
            svc = ConversationService(db)
            assert len(svc.load_session(sid)) == 1 + len(labels)
            seed = TranscriptManager(svc).get_committed_typed_turns()
            svc.close()
    assert [turn.text for turn in seed] == [NOTE]
    assert sum(s.count(NOTE) for s in _request(ProviderName.GEMINI, seed, False)) == 1
