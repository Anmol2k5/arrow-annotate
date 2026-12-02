"""
Versioned schema migrations (Phase 10).

Migrations are applied in order using SQLite's ``PRAGMA user_version`` as the
schema-version marker, so upgrades are idempotent and forward-only. Never edit a
released migration — append a new one instead.
"""

from __future__ import annotations

import logging
import sqlite3

log = logging.getLogger("arrow.storage.migrations")

# Migration 1 — original relational tables.
_MIGRATION_1 = """
CREATE TABLE IF NOT EXISTS sessions (
    capture_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    state TEXT NOT NULL,
    mode TEXT NOT NULL,
    project_id TEXT,
    raw_instruction TEXT,
    voice_transcript TEXT,
    provider TEXT,
    error TEXT
);

CREATE TABLE IF NOT EXISTS annotations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id TEXT NOT NULL,
    data TEXT NOT NULL,
    FOREIGN KEY(capture_id) REFERENCES sessions(capture_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id TEXT NOT NULL,
    path TEXT NOT NULL,
    type TEXT,
    FOREIGN KEY(capture_id) REFERENCES sessions(capture_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS contexts (
    capture_id TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    FOREIGN KEY(capture_id) REFERENCES sessions(capture_id) ON DELETE CASCADE
);
"""

# Migration 2 — Phase 10 relational redesign: projects, change requests,
# provider runs, status history, settings, and a deletion-retry queue.
_MIGRATION_2 = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    name TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS change_requests (
    capture_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    project_id TEXT,
    status TEXT NOT NULL DEFAULT 'ready',
    data TEXT NOT NULL,
    FOREIGN KEY(capture_id) REFERENCES sessions(capture_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS anchors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id TEXT NOT NULL,
    role TEXT NOT NULL,
    data TEXT NOT NULL,
    FOREIGN KEY(capture_id) REFERENCES sessions(capture_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS context_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id TEXT NOT NULL,
    role TEXT,
    source TEXT,
    confidence REAL,
    data TEXT NOT NULL,
    FOREIGN KEY(capture_id) REFERENCES sessions(capture_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS provider_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    notes TEXT,
    error TEXT,
    FOREIGN KEY(capture_id) REFERENCES sessions(capture_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    capture_id TEXT NOT NULL,
    status TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    detail TEXT,
    FOREIGN KEY(capture_id) REFERENCES sessions(capture_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS pending_asset_deletions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT NOT NULL,
    capture_id TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_assets_capture ON assets(capture_id);
CREATE INDEX IF NOT EXISTS idx_change_requests_created ON change_requests(created_at);
CREATE INDEX IF NOT EXISTS idx_status_history_capture ON status_history(capture_id);
"""

# Migration 3 — TaskBundles: group several captures under one instruction.
# Captures without a task stay valid; task_id is nullable so no existing row
# is rewritten and no asset ownership changes.
_MIGRATION_3 = """
CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    project_id TEXT,
    project_path TEXT,
    title TEXT NOT NULL DEFAULT '',
    instruction TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft'
);

CREATE TABLE IF NOT EXISTS task_captures (
    task_id TEXT NOT NULL,
    capture_id TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (task_id, capture_id),
    FOREIGN KEY(task_id) REFERENCES tasks(task_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_task_captures_capture ON task_captures(capture_id);
CREATE INDEX IF NOT EXISTS idx_tasks_updated ON tasks(updated_at);
"""

# Migration 4 — make desktop captures saved before this release visible to MCP.
_MIGRATION_4 = """
INSERT INTO change_requests (capture_id, created_at, updated_at, project_id, status, data)
SELECT s.capture_id, s.created_at, s.updated_at, s.project_id, 'ready',
       CASE WHEN json_valid(legacy.request) THEN
           CASE WHEN json_type(legacy.request) = 'object' THEN legacy.request ELSE '{}' END
       ELSE '{}' END
FROM sessions s
JOIN (
    SELECT capture_id,
           CASE WHEN json_valid(data) THEN json_extract(data, '$.change_request') END AS request
    FROM contexts
) legacy ON legacy.capture_id = s.capture_id
WHERE TRUE
ON CONFLICT(capture_id) DO NOTHING;
"""

# Ordered list of (version, sql). Version equals the target user_version.
MIGRATIONS: list[tuple[int, str]] = [
    (1, _MIGRATION_1),
    (2, _MIGRATION_2),
    (3, _MIGRATION_3),
    (4, _MIGRATION_4),
]

LATEST_VERSION = MIGRATIONS[-1][0]


def run_migrations(conn: sqlite3.Connection) -> int:
    """Apply all pending migrations. Returns the resulting schema version."""
    current = conn.execute("PRAGMA user_version;").fetchone()[0]
    for version, sql in MIGRATIONS:
        if version > current:
            log.info("Applying schema migration %d", version)
            conn.executescript(sql)
            conn.execute(f"PRAGMA user_version = {version};")
            current = version
    conn.commit()
    return current


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version;").fetchone()[0]


__all__ = ["MIGRATIONS", "LATEST_VERSION", "run_migrations", "schema_version"]
