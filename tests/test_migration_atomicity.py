"""Regression coverage for failure and retry at SQLite migration boundaries."""
from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from core.errors import MigrationError
from persistence.migrations import _MIGRATIONS, CURRENT_VERSION, get_current_version, run_migrations


@pytest.mark.parametrize(
    ("prior_version", "denied_index"),
    [
        (0, "idx_turns_session"),
        (6, "idx_audit_timestamp"),
        (7, "idx_smc_session"),
        (8, "idx_smc_scope"),
    ],
)
def test_failed_step_rolls_back_and_can_be_retried(
    tmp_path: Path, prior_version: int, denied_index: str,
) -> None:
    path = tmp_path / "sessions.db"
    schema_query = "SELECT type, name, sql FROM sqlite_schema ORDER BY name"
    session_query = "SELECT id, name, objective FROM sessions"
    turn_query = "SELECT session_id, speaker, text FROM turns"
    with closing(sqlite3.connect(path)) as conn:
        for version, migrate in _MIGRATIONS:
            if version > prior_version:
                break
            migrate(conn)
        if prior_version:
            conn.execute("INSERT INTO schema_version VALUES (?)", (prior_version,))
            conn.execute(
                "INSERT INTO sessions (id, name, objective, created_at, updated_at) "
                "VALUES ('s', 'Saved', 'Review', '1', '1')"
            )
            conn.execute(
                "INSERT INTO turns (session_id, speaker, role, text, created_at) "
                "VALUES ('s', 'user', 'user', 'Hello', '1')"
            )
        conn.commit()
        schema_before = conn.execute(schema_query).fetchall()

        def deny_index(action: int, name: str | None, *_: object) -> int:
            if action == sqlite3.SQLITE_CREATE_INDEX and name == denied_index:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(deny_index)
        with pytest.raises(MigrationError, match=f"v{prior_version + 1} failed .* v{prior_version}") as caught:
            run_migrations(conn)
        assert isinstance(caught.value.__cause__, sqlite3.DatabaseError)
        assert not conn.in_transaction

    with closing(sqlite3.connect(path)) as retry:
        assert get_current_version(retry) == prior_version
        assert retry.execute(schema_query).fetchall() == schema_before
        if prior_version:
            assert retry.execute(session_query).fetchall() == [("s", "Saved", "Review")]
            assert retry.execute(turn_query).fetchall() == [("s", "user", "Hello")]
        run_migrations(retry)
        assert get_current_version(retry) == CURRENT_VERSION
        assert retry.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        if prior_version:
            assert retry.execute(session_query).fetchall() == [("s", "Saved", "Review")]
            assert retry.execute(turn_query).fetchall() == [("s", "user", "Hello")]


def test_two_openers_upgrade_once(tmp_path: Path) -> None:
    path = tmp_path / "shared.db"
    waiting = threading.Barrier(3, timeout=5)

    def open_database() -> int:
        with closing(sqlite3.connect(path, timeout=8)) as conn:
            def wait_for_other_opener(sql: str) -> None:
                if sql.startswith("BEGIN"):
                    conn.set_trace_callback(None)
                    waiting.wait()

            conn.set_trace_callback(wait_for_other_opener)
            run_migrations(conn)
            return get_current_version(conn)

    with ThreadPoolExecutor(max_workers=2) as pool:
        with closing(sqlite3.connect(path)) as lock:
            lock.execute("BEGIN IMMEDIATE")
            openers = [pool.submit(open_database) for _ in range(2)]
            waiting.wait()
            lock.commit()
        assert [result.result() for result in openers] == [CURRENT_VERSION, CURRENT_VERSION]
