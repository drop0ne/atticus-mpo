"""
persistence/migrations.py
─────────────────────────
Schema versioning and migration for the SQLite database.

Strategy:
- A `schema_version` table holds a single integer row.
- Each migration is a function that takes a connection and applies DDL.
- Migrations are applied in order, each in its own transaction.
- If any migration fails, the DB is left at the last successfully applied version.
- Migrations are append-only — never modify an existing migration.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Final

from core.errors import MigrationError
from core.logging_config import get_logger

log = get_logger("migrations")

CURRENT_VERSION: Final[int] = 9

# ─────────────────────────────────────────────────────────────────────────────
# Migration functions — one per schema version step
# ─────────────────────────────────────────────────────────────────────────────

def _migration_v1(conn: sqlite3.Connection) -> None:
    """Initial schema: sessions + turns + schema_version."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            id          TEXT    PRIMARY KEY,
            name        TEXT    NOT NULL,
            objective   TEXT    NOT NULL DEFAULT '',
            created_at  TEXT    NOT NULL,
            updated_at  TEXT    NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS turns (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id  TEXT    NOT NULL,
            speaker     TEXT    NOT NULL,
            role        TEXT    NOT NULL,
            text        TEXT    NOT NULL,
            created_at  TEXT    NOT NULL,
            token_count INTEGER NOT NULL DEFAULT 0,
            plugin_name TEXT,
            FOREIGN KEY (session_id) REFERENCES sessions(id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id)")


def _migration_v2(conn: sqlite3.Connection) -> None:
    """Add active_pack_id column to sessions table."""
    conn.execute("ALTER TABLE sessions ADD COLUMN active_pack_id TEXT")


def _migration_v3(conn: sqlite3.Connection) -> None:
    """Add persisted session usage / cost telemetry columns."""
    conn.execute("ALTER TABLE sessions ADD COLUMN total_tokens INTEGER NOT NULL DEFAULT 0")
    conn.execute("ALTER TABLE sessions ADD COLUMN total_input_tokens INTEGER NOT NULL DEFAULT 0")
    conn.execute("ALTER TABLE sessions ADD COLUMN total_output_tokens INTEGER NOT NULL DEFAULT 0")
    conn.execute("ALTER TABLE sessions ADD COLUMN total_cost_usd REAL NOT NULL DEFAULT 0.0")


def _migration_v4(conn: sqlite3.Connection) -> None:
    """Add TTS cost persistence columns to sessions table."""
    conn.execute("ALTER TABLE sessions ADD COLUMN total_tts_cost_usd REAL NOT NULL DEFAULT 0.0")
    conn.execute("ALTER TABLE sessions ADD COLUMN total_tts_input_tokens INTEGER NOT NULL DEFAULT 0")


def _migration_v5(conn: sqlite3.Connection) -> None:
    """Add visibility column to turns table (D130).

    Backfills all existing rows with 'user' (visible by default).
    New system/meta turns will be inserted with 'internal'.
    """
    conn.execute("ALTER TABLE turns ADD COLUMN visibility TEXT NOT NULL DEFAULT 'user'")


def _migration_v6(conn: sqlite3.Connection) -> None:
    """Add per-turn cost tracking to turns table (D132).

    Enables cost to persist per-turn and survive session reloads.
    Backfills existing rows with 0.0.
    """
    conn.execute("ALTER TABLE turns ADD COLUMN cost_usd REAL NOT NULL DEFAULT 0.0")


def _migration_v7(conn: sqlite3.Connection) -> None:
    """Add durable audit_log table (v5.0.0-alpha.1).

    Records major state mutations with correlation context for
    post-incident reconstruction and lineage queries.
    """
    conn.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp_utc   TEXT    NOT NULL,
            correlation_id  TEXT    NOT NULL,
            session_id      TEXT,
            worker_id       TEXT,
            actor           TEXT    NOT NULL DEFAULT 'system',
            action          TEXT    NOT NULL,
            target_type     TEXT    NOT NULL,
            target_id       TEXT,
            before_state    TEXT,
            after_state     TEXT,
            detail          TEXT
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_correlation ON audit_log(correlation_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_session ON audit_log(session_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log(action)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON audit_log(timestamp_utc)")


def _migration_v8(conn: sqlite3.Connection) -> None:
    """Add session hierarchy and stored memory cells (v5.0.0-alpha.3).

    - parent_session_id on sessions enables parent/child relationships
      for the upcoming WorkerFactory (alpha.4).
    - stored_memory_cells table stores distilled agentic findings.
    """
    conn.execute(
        "ALTER TABLE sessions ADD COLUMN parent_session_id TEXT"
    )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS stored_memory_cells (
            id                TEXT    PRIMARY KEY,
            session_id        TEXT    NOT NULL,
            source_worker_id  TEXT,
            content           TEXT    NOT NULL,
            created_at        TEXT    NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_smc_session ON stored_memory_cells(session_id)")


def _migration_v9(conn: sqlite3.Connection) -> None:
    """Add compact context-bearing fields to stored_memory_cells.

    v5.0.1 memory-engine upgrade:
    - preserves backward compatibility with existing stored cells
    - stores bounded reusable context for safer retrieval/rehydration
    - keeps existing content field as the primary finding payload
    """
    conn.execute("ALTER TABLE stored_memory_cells ADD COLUMN context_summary TEXT NOT NULL DEFAULT ''")
    conn.execute("ALTER TABLE stored_memory_cells ADD COLUMN context_scope TEXT NOT NULL DEFAULT 'session'")
    conn.execute("ALTER TABLE stored_memory_cells ADD COLUMN context_tags_json TEXT NOT NULL DEFAULT '[]'")
    conn.execute("ALTER TABLE stored_memory_cells ADD COLUMN baseline_app_version TEXT NOT NULL DEFAULT ''")
    conn.execute("ALTER TABLE stored_memory_cells ADD COLUMN baseline_framework_version TEXT NOT NULL DEFAULT ''")
    conn.execute("ALTER TABLE stored_memory_cells ADD COLUMN active_pack_id TEXT")
    conn.execute("ALTER TABLE stored_memory_cells ADD COLUMN parent_cell_id TEXT")
    conn.execute("ALTER TABLE stored_memory_cells ADD COLUMN source_turn_start INTEGER")
    conn.execute("ALTER TABLE stored_memory_cells ADD COLUMN source_turn_end INTEGER")
    conn.execute("ALTER TABLE stored_memory_cells ADD COLUMN context_fingerprint TEXT NOT NULL DEFAULT ''")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_smc_scope ON stored_memory_cells(context_scope)")


# Registry: list of (target_version, migration_fn)
# Append new entries here when schema changes.
_MIGRATIONS: list[tuple[int, Callable[[sqlite3.Connection], None]]] = [
    (1, _migration_v1),
    (2, _migration_v2),
    (3, _migration_v3),
    (4, _migration_v4),
    (5, _migration_v5),
    (6, _migration_v6),
    (7, _migration_v7),
    (8, _migration_v8),
    (9, _migration_v9),
]


# ─────────────────────────────────────────────────────────────────────────────
# Migration runner
# ─────────────────────────────────────────────────────────────────────────────

def get_current_version(conn: sqlite3.Connection) -> int:
    try:
        row = conn.execute("SELECT version FROM schema_version").fetchone()
        return int(row[0]) if row else 0
    except sqlite3.OperationalError:
        return 0  # schema_version table doesn't exist yet


def run_migrations(conn: sqlite3.Connection) -> None:
    """
    Apply all pending migrations up to CURRENT_VERSION.
    Each migration owns a write transaction, including its version update.
    """
    current = get_current_version(conn)
    if current >= CURRENT_VERSION:
        return

    log.info("Database at schema v%d, target v%d — running migrations", current, CURRENT_VERSION)

    for target_version, migration_fn in _MIGRATIONS:
        if target_version <= current:
            continue
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise MigrationError(
                f"Could not start migration to v{target_version}", detail=str(exc),
            ) from exc

        try:
            # Another opener can finish this migration while we wait for the writer lock.
            current = get_current_version(conn)
            if current >= target_version:
                conn.execute("COMMIT")
                continue
            migration_fn(conn)
            # Update or insert schema_version
            if conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 0:
                conn.execute("INSERT INTO schema_version (version) VALUES (?)", (target_version,))
            else:
                conn.execute("UPDATE schema_version SET version = ?", (target_version,))
            conn.execute("COMMIT")
            log.info("Applied migration to schema v%d", target_version)
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise MigrationError(
                f"Migration to v{target_version} failed — database left at v{current}",
                detail=str(exc),
            ) from exc
