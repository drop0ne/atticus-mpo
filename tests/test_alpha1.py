"""
tests/test_alpha1.py
────────────────────
v5.0.0-alpha.1 acceptance tests:
  Part 1 — DB/model correctness, DEBT-05 tuple fields
  Part 2 — Trace context propagation
  Part 3 — Audit trail emission and queryability
  Part 4 — Data lineage / mutation transparency
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from core.trace_context import bind_trace, current_trace, trace_fields
from core.types import (
    APP_VERSION,
    SCHEMA_VERSION,
    ProgramSettings,
    Role,
    Speaker,
    Turn,
    settings_from_dict,
    settings_to_storable_dict,
)
from persistence.migrations import CURRENT_VERSION, run_migrations
from persistence.sqlite_store import SqliteStore
from services.audit_service import AuditService

# ─────────────────────────── Part 1: DB/model correctness ─────────────────────


class TestSchemaVersionAlignment:
    """SCHEMA_VERSION in types.py must match CURRENT_VERSION in migrations.py."""

    def test_schema_version_matches_migration(self) -> None:
        assert SCHEMA_VERSION == CURRENT_VERSION == 8

    def test_app_version_is_alpha1(self) -> None:
        assert APP_VERSION.startswith("v5.0.0")


class TestMigrationV7AuditLog:
    """Migration v7 must create the audit_log table."""

    def test_migration_creates_audit_log_table(self, tmp_path: Path) -> None:
        db_path = tmp_path / "test.db"
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        run_migrations(conn)

        # Verify audit_log table exists with expected columns
        cursor = conn.execute("PRAGMA table_info(audit_log)")
        columns = {row[1] for row in cursor.fetchall()}
        expected = {
            "id", "timestamp_utc", "correlation_id", "session_id",
            "worker_id", "actor", "action", "target_type", "target_id",
            "before_state", "after_state", "detail",
        }
        assert expected.issubset(columns)
        conn.close()

    def test_migration_creates_audit_indexes(self, tmp_path: Path) -> None:
        db_path = tmp_path / "test.db"
        conn = sqlite3.connect(str(db_path))
        run_migrations(conn)

        indexes = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='audit_log'"
        ).fetchall()
        index_names = {row[0] for row in indexes}
        assert "idx_audit_correlation" in index_names
        assert "idx_audit_session" in index_names
        assert "idx_audit_action" in index_names
        assert "idx_audit_timestamp" in index_names
        conn.close()


class TestTurnCostUsdAlignment:
    """Turn.cost_usd must persist end-to-end through the DB."""

    def test_turn_has_cost_usd_field(self) -> None:
        turn = Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="hello")
        assert turn.cost_usd == 0.0

    def test_turn_cost_usd_in_to_dict(self) -> None:
        turn = Turn(speaker=Speaker.OPENAI, role=Role.ASSISTANT, text="hello", cost_usd=0.0042)
        d = turn.to_dict()
        assert d["cost_usd"] == 0.0042

    def test_turn_cost_usd_from_dict(self) -> None:
        raw = {
            "speaker": "openai", "role": "assistant", "text": "hi",
            "cost_usd": 0.0055,
        }
        turn = Turn.from_dict(raw)
        assert turn.cost_usd == 0.0055

    def test_turn_cost_usd_roundtrip_via_store(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("test")
            turn = Turn(
                speaker=Speaker.OPENAI, role=Role.ASSISTANT,
                text="hello", token_count=100, cost_usd=0.0033,
            )
            store.append_turn(sid, turn)
            loaded = store.load_turns(sid)
            assert len(loaded) == 1
            assert loaded[0].cost_usd == pytest.approx(0.0033)

    def test_turns_db_column_exists(self, tmp_path: Path) -> None:
        db_path = tmp_path / "test.db"
        conn = sqlite3.connect(str(db_path))
        run_migrations(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(turns)").fetchall()}
        assert "cost_usd" in columns
        conn.close()


class TestDebt05TupleFields:
    """DEBT-05: ProgramSettings collection fields must be tuples, not lists."""

    def test_appconfig_fields_are_tuples(self) -> None:
        cfg = ProgramSettings()
        assert isinstance(cfg.active_plugins, tuple)
        assert isinstance(cfg.active_memory_cells, tuple)
        assert isinstance(cfg.enabled_providers, tuple)
        assert isinstance(cfg.participant_order, tuple)

    def test_settings_from_dict_returns_tuples(self) -> None:
        raw = {
            "active_plugins": ["echo"],
            "active_memory_cells": ["atticus_identity_v1"],
            "enabled_providers": ["openai", "gemini"],
            "participant_order": ["gemini", "openai"],
        }
        cfg = settings_from_dict(raw)
        assert isinstance(cfg.active_plugins, tuple)
        assert cfg.active_plugins == ("echo",)
        assert isinstance(cfg.enabled_providers, tuple)
        assert cfg.enabled_providers == ("openai", "gemini")

    def test_settings_to_storable_dict_returns_lists(self) -> None:
        """JSON serialization needs lists, not tuples."""
        cfg = ProgramSettings()
        d = settings_to_storable_dict(cfg)
        assert isinstance(d["active_plugins"], list)
        assert isinstance(d["enabled_providers"], list)

    def test_frozen_tuple_fields_reject_mutation(self) -> None:
        cfg = ProgramSettings()
        with pytest.raises(AttributeError):
            cfg.active_plugins = ("changed",)  # type: ignore[misc]


# ─────────────────────────── Part 2: Trace context ────────────────────────────


class TestTraceContext:
    """Trace context must propagate correlation IDs."""

    def test_default_trace_has_correlation_id(self) -> None:
        ctx = current_trace()
        assert ctx.correlation_id is not None
        assert len(ctx.correlation_id) > 0

    def test_bind_trace_sets_context(self) -> None:
        with bind_trace(session_id="s1", worker_id="w1", actor="test") as ctx:
            assert ctx.session_id == "s1"
            assert ctx.worker_id == "w1"
            inner = current_trace()
            assert inner.session_id == "s1"

    def test_bind_trace_restores_on_exit(self) -> None:
        before = current_trace()
        with bind_trace(session_id="temporary"):
            pass
        after = current_trace()
        assert after.session_id == before.session_id

    def test_trace_fields_returns_dict(self) -> None:
        with bind_trace(session_id="s2", actor="user") as ctx:
            fields = trace_fields()
            assert fields["session_id"] == "s2"
            assert fields["actor"] == "user"
            assert fields["correlation_id"] == ctx.correlation_id

    def test_custom_correlation_id(self) -> None:
        with bind_trace(correlation_id="custom123") as ctx:
            assert ctx.correlation_id == "custom123"


# ─────────────────────────── Part 3: Audit trail ──────────────────────────────


class TestAuditService:
    """Audit records must be emitted and queryable."""

    @pytest.fixture()
    def audit_conn(self, tmp_path: Path) -> sqlite3.Connection:
        db_path = tmp_path / "audit_test.db"
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        run_migrations(conn)
        return conn

    def test_record_writes_to_db(self, audit_conn: sqlite3.Connection) -> None:
        audit = AuditService(audit_conn)
        with bind_trace(session_id="s1", actor="test"):
            audit.record(
                action="session.create",
                target_type="session",
                target_id="s1",
                after_state={"name": "Test Session"},
            )
        rows = audit_conn.execute("SELECT * FROM audit_log").fetchall()
        assert len(rows) == 1
        row = dict(rows[0])
        assert row["action"] == "session.create"
        assert row["target_type"] == "session"
        assert row["target_id"] == "s1"
        assert row["session_id"] == "s1"
        assert row["actor"] == "test"
        assert '"name": "Test Session"' in (row["after_state"] or "")

    def test_record_carries_correlation_id(self, audit_conn: sqlite3.Connection) -> None:
        audit = AuditService(audit_conn)
        with bind_trace(correlation_id="corr42", session_id="sx"):
            audit.record(action="test.action", target_type="test")
        row = dict(audit_conn.execute("SELECT * FROM audit_log").fetchone())
        assert row["correlation_id"] == "corr42"

    def test_query_by_action(self, audit_conn: sqlite3.Connection) -> None:
        audit = AuditService(audit_conn)
        audit.record(action="session.create", target_type="session", target_id="s1")
        audit.record(action="turn.append", target_type="turn", target_id="s1")
        audit.record(action="session.create", target_type="session", target_id="s2")
        results = audit.query(action="session.create")
        assert len(results) == 2

    def test_query_by_session_id(self, audit_conn: sqlite3.Connection) -> None:
        audit = AuditService(audit_conn)
        with bind_trace(session_id="abc"):
            audit.record(action="test.a", target_type="t")
        with bind_trace(session_id="def"):
            audit.record(action="test.b", target_type="t")
        results = audit.query(session_id="abc")
        assert len(results) == 1
        assert results[0]["action"] == "test.a"

    def test_audit_does_not_crash_on_failure(self, tmp_path: Path) -> None:
        """Audit write failures must not crash the app."""
        conn = sqlite3.connect(":memory:")
        # No migration — audit_log table doesn't exist
        audit = AuditService(conn)
        # Should log warning but not raise
        audit.record(action="should.fail", target_type="test")
        conn.close()


class TestSqliteStoreAuditIntegration:
    """SqliteStore mutations must emit audit records."""

    def test_new_session_emits_audit(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            with bind_trace(actor="operator"):
                sid = store.new_session("Test", objective="obj1")
            records = store.audit.query(action="session.create")
            assert len(records) == 1
            assert records[0]["target_id"] == sid

    def test_append_turn_emits_audit(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("Test")
            turn = Turn(speaker=Speaker.USER, role=Role.USER, text="hello")
            store.append_turn(sid, turn)
            records = store.audit.query(action="turn.append")
            assert len(records) == 1

    def test_delete_session_emits_audit(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("To Delete")
            store.delete_session(sid)
            records = store.audit.query(action="session.delete")
            assert len(records) == 1
            assert records[0]["target_id"] == sid

    def test_export_emits_audit(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("Export Test")
            turn = Turn(speaker=Speaker.USER, role=Role.USER, text="hi")
            store.append_turn(sid, turn)
            out = tmp_path / "export.md"
            store.export_markdown(out, [turn], "obj", session_name="test")
            records = store.audit.query(action="transcript.export_markdown")
            assert len(records) == 1

    def test_update_usage_emits_audit(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("Usage Test")
            store.update_session_usage(
                sid, total_tokens=500, total_input_tokens=200,
                total_output_tokens=300, total_cost_usd=0.01,
            )
            records = store.audit.query(action="session.update_usage")
            assert len(records) == 1

    def test_clear_turns_emits_audit(self, tmp_path: Path) -> None:
        with SqliteStore(tmp_path / "test.db") as store:
            sid = store.new_session("Clear Test")
            store.clear_session_turns(sid)
            records = store.audit.query(action="session.clear_turns")
            assert len(records) == 1
