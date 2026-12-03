"""tests/test_storage.py — SqliteStore integration tests."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.types import Role, Speaker, Turn
from persistence.sqlite_store import SqliteStore


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    s = SqliteStore(tmp_path / "test.db")
    s.open()
    yield s
    s.close()


class TestSessionLifecycle:
    def test_new_session_and_list(self, store: SqliteStore) -> None:
        sid = store.new_session("test", "do things")
        sessions = store.list_sessions()
        assert any(s.id == sid for s in sessions)

    def test_get_session(self, store: SqliteStore) -> None:
        sid = store.new_session("my session", "objective text")
        si = store.get_session(sid)
        assert si is not None
        assert si.name == "my session"
        assert si.objective == "objective text"

    def test_get_session_missing_returns_none(self, store: SqliteStore) -> None:
        assert store.get_session("nonexistent-id") is None

    def test_rename_session(self, store: SqliteStore) -> None:
        sid = store.new_session("old name")
        store.rename_session(sid, "new name")
        si = store.get_session(sid)
        assert si is not None and si.name == "new name"

    def test_delete_session(self, store: SqliteStore) -> None:
        sid = store.new_session("to delete")
        store.delete_session(sid)
        assert store.get_session(sid) is None

    def test_delete_session_removes_turns(self, store: SqliteStore) -> None:
        sid = store.new_session("s")
        turn = Turn(speaker=Speaker.USER, role=Role.USER, text="hi")
        store.append_turn(sid, turn)
        store.delete_session(sid)
        # Re-open store to verify turns are gone
        new_store = SqliteStore(store._path)
        new_store.open()
        turns = new_store.load_turns(sid)
        new_store.close()
        assert turns == []


class TestTurnPersistence:

    def test_update_session_usage_roundtrip(self, store: SqliteStore) -> None:
        sid = store.new_session("usage")
        store.update_session_usage(
            sid,
            total_tokens=55,
            total_input_tokens=144,
            total_output_tokens=55,
            total_cost_usd=1.2345,
        )
        si = store.get_session(sid)
        assert si is not None
        assert si.total_tokens == 55
        assert si.total_input_tokens == 144
        assert si.total_output_tokens == 55
        assert abs(si.total_cost_usd - 1.2345) < 1e-9

    def test_clear_session_turns_resets_usage(self, store: SqliteStore) -> None:
        sid = store.new_session("usage")
        store.update_session_usage(
            sid,
            total_tokens=10,
            total_input_tokens=30,
            total_output_tokens=10,
            total_cost_usd=0.42,
        )
        store.clear_session_turns(sid)
        si = store.get_session(sid)
        assert si is not None
        assert si.total_tokens == 0
        assert si.total_input_tokens == 0
        assert si.total_output_tokens == 0
        assert si.total_cost_usd == 0.0
    def test_append_and_load(self, store: SqliteStore) -> None:
        sid = store.new_session("s")
        t1 = Turn(speaker=Speaker.USER, role=Role.USER, text="hello")
        t2 = Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="world", token_count=5)
        store.append_turn(sid, t1)
        store.append_turn(sid, t2)
        loaded = store.load_turns(sid)
        assert len(loaded) == 2
        assert loaded[0].text == "hello"
        assert loaded[1].token_count == 5

    def test_clear_session_turns(self, store: SqliteStore) -> None:
        sid = store.new_session("s")
        store.append_turn(sid, Turn(speaker=Speaker.USER, role=Role.USER, text="a"))
        store.clear_session_turns(sid)
        assert store.load_turns(sid) == []

    def test_plugin_turn_roundtrip(self, store: SqliteStore) -> None:
        sid = store.new_session("s")
        turn = Turn(
            speaker=Speaker.PLUGIN, role=Role.TOOL_RESULT,
            text="output", plugin_name="word_count"
        )
        store.append_turn(sid, turn)
        loaded = store.load_turns(sid)
        assert loaded[0].plugin_name == "word_count"
        assert loaded[0].speaker == Speaker.PLUGIN

    # -- Patch 1 (ORCH-KERNEL-STAB-v1): tail-window correctness ----------

    def test_load_turns_returns_newest_when_over_limit(self, store: SqliteStore) -> None:
        """When session has more turns than limit, load_turns must return
        the NEWEST limit turns, not the oldest."""
        sid = store.new_session("tail-test")
        for i in range(150):
            store.append_turn(
                sid, Turn(speaker=Speaker.USER, role=Role.USER, text=f"turn-{i}"),
            )
        loaded = store.load_turns(sid, limit=50)
        assert len(loaded) == 50
        # First returned turn should be turn-100 (the oldest within newest 50)
        assert loaded[0].text == "turn-100"
        # Last returned turn should be turn-149 (the actual latest)
        assert loaded[-1].text == "turn-149"

    def test_load_turns_preserves_chronological_order(self, store: SqliteStore) -> None:
        """Returned turns must be in ascending chronological order even
        though the inner query uses DESC."""
        sid = store.new_session("order-test")
        for i in range(80):
            store.append_turn(
                sid, Turn(speaker=Speaker.USER, role=Role.USER, text=f"t-{i}"),
            )
        loaded = store.load_turns(sid, limit=30)
        texts = [t.text for t in loaded]
        expected = [f"t-{i}" for i in range(50, 80)]
        assert texts == expected

    def test_load_turns_under_limit_returns_all(self, store: SqliteStore) -> None:
        """When session has fewer turns than limit, all turns are returned."""
        sid = store.new_session("small-session")
        for i in range(5):
            store.append_turn(
                sid, Turn(speaker=Speaker.USER, role=Role.USER, text=f"s-{i}"),
            )
        loaded = store.load_turns(sid, limit=100)
        assert len(loaded) == 5
        assert loaded[0].text == "s-0"
        assert loaded[-1].text == "s-4"


class TestExport:
    def test_export_markdown(self, store: SqliteStore, tmp_path: Path) -> None:
        turns = [
            Turn(speaker=Speaker.USER, role=Role.USER, text="question"),
            Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="answer"),
        ]
        out = tmp_path / "out.md"
        store.export_markdown(out, turns, "test objective", "my session")
        content = out.read_text(encoding="utf-8")
        assert "my session" in content
        assert "test objective" in content
        assert "question" in content
        assert "answer" in content

    def test_export_jsonl(self, store: SqliteStore, tmp_path: Path) -> None:
        turns = [Turn(speaker=Speaker.USER, role=Role.USER, text="hi")]
        out = tmp_path / "out.jsonl"
        store.export_jsonl(out, turns)
        lines = out.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 1
        obj = json.loads(lines[0])
        assert obj["text"] == "hi"
        assert obj["speaker"] == "user"


class TestStoreLifecycle:
    def test_context_manager(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "t.db") as store:
            sid = store.new_session("ctx")
            assert store.get_session(sid) is not None

    def test_double_close_safe(self, tmp_path: Path) -> None:
        s = SqliteStore(tmp_path / "t.db")
        s.open()
        s.close()
        s.close()  # should not raise

    def test_not_open_raises(self, tmp_path: Path) -> None:
        s = SqliteStore(tmp_path / "t.db")
        from core.errors import PersistenceError
        with pytest.raises(PersistenceError):
            s.list_sessions()

    def test_migration_runs_on_open(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "t.db") as store:
            from persistence.migrations import CURRENT_VERSION, get_current_version
            assert get_current_version(store._db) == CURRENT_VERSION


class TestActivePackIdPersistence:
    def test_new_session_with_pack_id(self, store: SqliteStore) -> None:
        sid = store.new_session("test", "obj", active_pack_id="pack_abc")
        si = store.get_session(sid)
        assert si is not None
        assert si.active_pack_id == "pack_abc"

    def test_new_session_pack_id_defaults_none(self, store: SqliteStore) -> None:
        sid = store.new_session("test")
        si = store.get_session(sid)
        assert si is not None
        assert si.active_pack_id is None

    def test_update_session_pack_id_roundtrip(self, store: SqliteStore) -> None:
        sid = store.new_session("test")
        store.update_session_pack_id(sid, "pack_def")
        si = store.get_session(sid)
        assert si is not None
        assert si.active_pack_id == "pack_def"

    def test_update_session_pack_id_to_none(self, store: SqliteStore) -> None:
        sid = store.new_session("test", active_pack_id="some_pack")
        store.update_session_pack_id(sid, None)
        si = store.get_session(sid)
        assert si is not None
        assert si.active_pack_id is None

    def test_list_sessions_includes_pack_id(self, store: SqliteStore) -> None:
        store.new_session("s1", active_pack_id="pack_a")
        store.new_session("s2", active_pack_id="pack_b")
        sessions = store.list_sessions()
        pack_ids = {s.name: s.active_pack_id for s in sessions}
        assert pack_ids["s1"] == "pack_a"
        assert pack_ids["s2"] == "pack_b"

    def test_schema_v2_migration_on_existing_db(self, tmp_path: Path) -> None:
        """Verify v2 migration upgrades a v1 database."""
        import sqlite3
        db_path = tmp_path / "legacy.db"
        # Create a v1 database manually
        conn = sqlite3.connect(str(db_path))
        conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
        conn.execute("INSERT INTO schema_version (version) VALUES (1)")
        conn.execute("""
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY, name TEXT NOT NULL,
                objective TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE turns (
                id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
                speaker TEXT NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL,
                created_at TEXT NOT NULL, token_count INTEGER NOT NULL DEFAULT 0,
                plugin_name TEXT, FOREIGN KEY (session_id) REFERENCES sessions(id)
            )
        """)
        conn.execute("CREATE INDEX idx_turns_session ON turns(session_id)")
        conn.commit()
        conn.close()

        # Opening a v1 database applies every migration, including v2 active_pack_id.
        with SqliteStore(db_path) as store:
            from persistence.migrations import CURRENT_VERSION, get_current_version
            assert get_current_version(store._db) == CURRENT_VERSION
            sid = store.new_session("migrated", active_pack_id="test_pack")
            si = store.get_session(sid)
            assert si is not None
            assert si.active_pack_id == "test_pack"
            assert si.total_tokens == 0
            assert si.total_cost_usd == 0.0
