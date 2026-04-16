"""
tests/test_alpha3.py
────────────────────
v5.0.0-alpha.3 acceptance tests:
  Part 1 — Domain models (SessionInfo.parent_session_id, StoredMemoryCell)
  Part 2 — Schema v9 migration
  Part 3 — Persistence: parent_session_id round-trip, StoredMemoryCell CRUD
  Part 4 — ConversationService: new_session with parent, memory cell methods
"""
from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

import pytest

from core.types import (
    APP_VERSION,
    FRAMEWORK_VERSION,
    SCHEMA_VERSION,
    SessionInfo,
    StoredMemoryCell,
    now_iso,
)
from persistence.migrations import CURRENT_VERSION, get_current_version, run_migrations
from persistence.sqlite_store import SqliteStore
from services.conversation_service import ConversationService

# ─────────────────────────── Part 1: Domain models ───────────────────────────


class TestSessionInfoParentField:
    """SessionInfo must carry parent_session_id."""

    def test_default_parent_is_none(self) -> None:
        info = SessionInfo(
            id="s1", name="test", objective="obj",
            created_at=now_iso(), updated_at=now_iso(),
        )
        assert info.parent_session_id is None

    def test_parent_can_be_set(self) -> None:
        info = SessionInfo(
            id="child", name="child-session", objective="",
            created_at=now_iso(), updated_at=now_iso(),
            parent_session_id="parent-abc",
        )
        assert info.parent_session_id == "parent-abc"

    def test_frozen(self) -> None:
        info = SessionInfo(
            id="s1", name="test", objective="",
            created_at=now_iso(), updated_at=now_iso(),
        )
        with pytest.raises(AttributeError):
            info.parent_session_id = "changed"  # type: ignore[misc]


class TestStoredMemoryCell:
    """StoredMemoryCell must be frozen with required fields."""

    def test_required_fields(self) -> None:
        cell = StoredMemoryCell(
            id="mc1", session_id="s1", content="test finding",
        )
        assert cell.id == "mc1"
        assert cell.session_id == "s1"
        assert cell.content == "test finding"
        assert cell.source_worker_id is None
        assert cell.created_at  # auto-generated
        assert cell.context_scope == "session"
        assert cell.context_summary == "test finding"
        assert cell.baseline_app_version == APP_VERSION
        assert cell.baseline_framework_version == FRAMEWORK_VERSION
        assert cell.context_fingerprint

    def test_with_worker_id(self) -> None:
        cell = StoredMemoryCell(
            id="mc2", session_id="s1", content="result",
            source_worker_id="w42",
        )
        assert cell.source_worker_id == "w42"

    def test_extended_context_fields(self) -> None:
        cell = StoredMemoryCell(
            id="mcx",
            session_id="s1",
            content="finding",
            context_summary="summary",
            context_scope="project",
            context_tags=("memory", "project"),
            active_pack_id="engineering_standard",
            parent_cell_id="parent-1",
            source_turn_start=5,
            source_turn_end=8,
        )
        assert cell.context_summary == "summary"
        assert cell.context_scope == "project"
        assert cell.context_tags == ("memory", "project")
        assert cell.active_pack_id == "engineering_standard"
        assert cell.parent_cell_id == "parent-1"
        assert cell.source_turn_start == 5
        assert cell.source_turn_end == 8

    def test_frozen(self) -> None:
        cell = StoredMemoryCell(id="mc3", session_id="s1", content="x")
        with pytest.raises(AttributeError):
            cell.content = "changed"  # type: ignore[misc]

    def test_no_collision_with_memory_cell(self) -> None:
        """StoredMemoryCell must not collide with existing MemoryCell."""
        from core.memory_cells import MemoryCell
        assert StoredMemoryCell is not MemoryCell
        assert StoredMemoryCell.__name__ == "StoredMemoryCell"


# ─────────────────────────── Part 2: Schema v9 migration ─────────────────────


class TestMigrationV9:
    """Schema v9 must add context-bearing stored_memory_cells fields."""

    def test_schema_version_is_9(self) -> None:
        assert SCHEMA_VERSION == CURRENT_VERSION == 9

    def test_migration_creates_parent_column(self, tmp_path: Path) -> None:
        conn = sqlite3.connect(str(tmp_path / "test.db"))
        conn.row_factory = sqlite3.Row
        run_migrations(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()}
        assert "parent_session_id" in columns
        assert get_current_version(conn) == 9
        conn.close()

    def test_migration_creates_stored_memory_cells_table(self, tmp_path: Path) -> None:
        conn = sqlite3.connect(str(tmp_path / "test.db"))
        conn.row_factory = sqlite3.Row
        run_migrations(conn)
        tables = {
            row[0] for row in
            conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert "stored_memory_cells" in tables
        conn.close()

    def test_migration_creates_indexes(self, tmp_path: Path) -> None:
        conn = sqlite3.connect(str(tmp_path / "test.db"))
        run_migrations(conn)
        indexes = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='stored_memory_cells'"
        ).fetchall()
        index_names = {row[0] for row in indexes}
        assert "idx_smc_session" in index_names
        assert "idx_smc_scope" in index_names
        conn.close()

    def test_stored_memory_cells_columns(self, tmp_path: Path) -> None:
        conn = sqlite3.connect(str(tmp_path / "test.db"))
        run_migrations(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(stored_memory_cells)").fetchall()}
        expected = {
            "id", "session_id", "source_worker_id", "content", "created_at",
            "context_summary", "context_scope", "context_tags_json",
            "baseline_app_version", "baseline_framework_version", "active_pack_id",
            "parent_cell_id", "source_turn_start", "source_turn_end", "context_fingerprint",
        }
        assert expected.issubset(columns)
        conn.close()


# ─────────────────────────── Part 3: Persistence round-trip ──────────────────


class TestParentSessionIdPersistence:
    """parent_session_id must round-trip through SqliteStore."""

    def test_new_session_without_parent(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("top-level")
            info = store.get_session(sid)
            assert info is not None
            assert info.parent_session_id is None

    def test_new_session_with_parent(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            parent = store.new_session("parent")
            child = store.new_session("child", parent_session_id=parent)
            info = store.get_session(child)
            assert info is not None
            assert info.parent_session_id == parent

    def test_list_sessions_includes_parent(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            parent = store.new_session("parent")
            store.new_session("child", parent_session_id=parent)
            sessions = store.list_sessions()
            child_info = next(s for s in sessions if s.name == "child")
            assert child_info.parent_session_id == parent

    def test_parent_session_audit(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            parent = store.new_session("parent")
            store.new_session("child", parent_session_id=parent)
            records = store.audit.query(action="session.create")
            assert len(records) == 2
            child_record = records[0]  # most recent first
            assert "parent_session_id" in (child_record.get("after_state") or "")


class TestStoredMemoryCellPersistence:
    """StoredMemoryCell CRUD must work through SqliteStore."""

    def test_save_and_retrieve(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("test")
            cell = StoredMemoryCell(
                id=uuid.uuid4().hex[:12],
                session_id=sid,
                content="Test finding from worker",
                source_worker_id="w1",
                context_summary="worker summary",
                context_scope="project",
                context_tags=("worker", "finding"),
                active_pack_id="engineering_standard",
                parent_cell_id="parent-a",
                source_turn_start=1,
                source_turn_end=3,
            )
            store.save_memory_cell(cell)
            cells = store.get_memory_cells(sid)
            assert len(cells) == 1
            assert cells[0].id == cell.id
            assert cells[0].content == "Test finding from worker"
            assert cells[0].source_worker_id == "w1"
            assert cells[0].context_summary == "worker summary"
            assert cells[0].context_scope == "project"
            assert cells[0].context_tags == ("worker", "finding")
            assert cells[0].active_pack_id == "engineering_standard"
            assert cells[0].parent_cell_id == "parent-a"
            assert cells[0].source_turn_start == 1
            assert cells[0].source_turn_end == 3
            assert cells[0].context_fingerprint

    def test_empty_session_returns_empty_list(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("empty")
            cells = store.get_memory_cells(sid)
            assert cells == []

    def test_multiple_cells_ordered_by_time(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("multi")
            for i in range(3):
                cell = StoredMemoryCell(
                    id=f"cell-{i}",
                    session_id=sid,
                    content=f"Finding {i}",
                )
                store.save_memory_cell(cell)
            cells = store.get_memory_cells(sid)
            assert len(cells) == 3
            assert [c.id for c in cells] == ["cell-0", "cell-1", "cell-2"]

    def test_cells_scoped_to_session(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            s1 = store.new_session("session-1")
            s2 = store.new_session("session-2")
            store.save_memory_cell(StoredMemoryCell(id="c1", session_id=s1, content="for s1"))
            store.save_memory_cell(StoredMemoryCell(id="c2", session_id=s2, content="for s2"))
            assert len(store.get_memory_cells(s1)) == 1
            assert len(store.get_memory_cells(s2)) == 1
            assert store.get_memory_cells(s1)[0].content == "for s1"

    def test_save_emits_audit(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("audit-test")
            cell = StoredMemoryCell(id="ac1", session_id=sid, content="audited")
            store.save_memory_cell(cell)
            records = store.audit.query(action="memory_cell.save")
            assert len(records) == 1
            assert records[0]["target_id"] == "ac1"


# ─────────────────────────── Part 4: ConversationService ─────────────────────


class TestConversationServiceHierarchy:
    """ConversationService must expose parent_session_id and memory cell ops."""

    def test_new_session_without_parent(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            svc = ConversationService(store)
            sid = svc.new_session("top-level")
            info = store.get_session(sid)
            assert info is not None
            assert info.parent_session_id is None

    def test_new_session_with_parent(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            svc = ConversationService(store)
            parent = svc.new_session("parent")
            child = svc.new_session("child", parent_session_id=parent)
            info = store.get_session(child)
            assert info is not None
            assert info.parent_session_id == parent

    def test_memory_cell_save_and_list(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            svc = ConversationService(store)
            sid = svc.new_session("mc-test")
            cell = StoredMemoryCell(
                id="svc-mc1", session_id=sid,
                content="Service layer finding",
                context_scope="project",
            )
            svc.save_memory_cell(cell)
            cells = svc.get_memory_cells(sid)
            assert len(cells) == 1
            assert cells[0].id == "svc-mc1"
            assert cells[0].context_scope == "project"


# ─────────────────────────── Version guard ───────────────────────────────────


class TestAlpha3Version:
    def test_app_version(self) -> None:
        assert APP_VERSION.startswith("v5.0")
