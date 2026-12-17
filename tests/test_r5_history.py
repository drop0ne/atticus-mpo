"""Exercise ambiguous system labels at the provider boundary using synthetic history."""
from contextlib import ExitStack

import pytest

from core.types import ProviderName, Role, Speaker, Turn
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService
from services.provider_history import eligible_history
from services.transcript_manager import TranscriptManager
from tests.test_r4_fidelity import NOTE, PASSAGE, _export, _request

LABELS = ("[worker id legacy]", "[worker run-abc]", "[worker id:legacy]", "[worker:abc]")
QUOTED = "[worker run-abc] user quoting [worker id legacy]"


@pytest.mark.parametrize("provider", list(ProviderName))
@pytest.mark.parametrize("stream", [False, True], ids=["sync", "stream"])
@pytest.mark.parametrize("reopen", [False, True], ids=["immediate", "reopened"])
def test_worker_identifiers_stay_local_in_mocked_requests(tmp_path, provider, stream, reopen):
    path = tmp_path / "history.db"
    with ExitStack() as stores:
        db = stores.enter_context(SqliteStore(path))
        svc = ConversationService(db)
        sid = svc.new_session("history")
        hidden = [label + " PRIVATE_SYSTEM" for label in LABELS]
        for text in (*hidden, NOTE):
            svc.add_system_turn(text, visibility="internal")
        svc.add_user_turn(QUOTED)
        selected = _export(svc)
        if reopen:
            svc.close()
            stores.close()
            db = stores.enter_context(SqliteStore(path))
            svc = ConversationService(db)
            svc.load_session(sid)
        assert [turn.text for turn in svc.get_transcript()] == [*hidden, NOTE, QUOTED, selected]
        parts = _request(provider, TranscriptManager(svc).get_committed_typed_turns(), stream)
        svc.close()

    for value in (NOTE, QUOTED, selected, PASSAGE):
        assert sum(part.count(value) for part in parts) == 1
    assert [label for label, text in zip(LABELS, hidden, strict=True) if any(text in p for p in parts)] == []
    assert all("PRIVATE_" not in part for part in parts)


@pytest.mark.parametrize("label", [
    "  [WORKER  ID\tlegacy]", "[Worker run_demo]", "[worker run id abc]", "[worker task-alpha]",
])
def test_ambiguous_system_label_does_not_suppress_a_user_quotation(label):
    text = label + " sample"
    internal = Turn(Speaker.SYSTEM, Role.SYSTEM, text, visibility="internal")
    quote = Turn(Speaker.USER, Role.USER, text)
    assert eligible_history([internal, quote]) == (quote,)


@pytest.mark.parametrize("topic", [
    "[Worker identity]", "[Worker runbook]", "[Worker safety-training]", "[Worker rights]",
])
def test_topic_words_are_not_run_identifiers(topic):
    note = Turn(Speaker.SYSTEM, Role.SYSTEM, topic + " checklist", visibility="internal")
    assert eligible_history([note]) == (note,)
