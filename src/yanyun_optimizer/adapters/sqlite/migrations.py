"""Explicit SQLite schema migrations with automatic pre-migration hot backup snapshots."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from yanyun_optimizer.adapters.sqlite.connection import (
    immediate_transaction,
    open_sqlite_connection,
)
from yanyun_optimizer.domain.ids import utc_now_iso


@dataclass(frozen=True)
class Migration:
    """Single forward SQLite schema migration."""

    version: int
    description: str
    sql: str = ""
    apply_fn: Callable[[sqlite3.Connection], None] | None = None


@dataclass(frozen=True)
class MigrationResult:
    """Summary of applying migrations to a SQLite database."""

    previous_version: int
    current_version: int
    applied_versions: tuple[int, ...]
    pre_migration_snapshot_path: Path | None


V1_INITIAL_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS characters (
    character_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    server TEXT NOT NULL,
    game_version TEXT NOT NULL,
    rule_tier INTEGER NOT NULL,
    season_phase TEXT NOT NULL,
    active_loadout_id TEXT,
    state_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS equipments (
    equipment_id TEXT PRIMARY KEY,
    character_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    slot_type TEXT NOT NULL,
    weapon_subtype TEXT,
    rarity TEXT NOT NULL,
    name TEXT NOT NULL,
    craft_score INTEGER NOT NULL DEFAULT 0,
    origin_tier INTEGER,
    current_tier INTEGER NOT NULL,
    is_chengyin INTEGER NOT NULL DEFAULT 0,
    initial_set_id TEXT,
    unlocked_set_ids_json TEXT NOT NULL DEFAULT '[]',
    tuned_count INTEGER NOT NULL DEFAULT 0,
    is_fully_tuned INTEGER NOT NULL DEFAULT 0,
    transmute_status TEXT NOT NULL,
    transmute_history_completeness TEXT NOT NULL,
    transmuted_slot_index INTEGER,
    historical_transmuted_stats_json TEXT NOT NULL DEFAULT '[]',
    in_game_preview_pool_json TEXT,
    historical_transmute_vault_json TEXT NOT NULL DEFAULT '[]',
    last_transmute_at TEXT,
    cooldown_evidence TEXT NOT NULL,
    cooldown_confirmed_at TEXT,
    last_reset_at TEXT,
    reset_cooldown_evidence TEXT NOT NULL,
    reset_count INTEGER NOT NULL DEFAULT 0,
    dingyin_reforge_count INTEGER NOT NULL DEFAULT 0,
    lifecycle_status TEXT NOT NULL,
    is_locked INTEGER NOT NULL DEFAULT 0,
    is_protected INTEGER NOT NULL DEFAULT 0,
    graduated_for_paths_json TEXT NOT NULL DEFAULT '[]',
    reserved_for_paths_json TEXT NOT NULL DEFAULT '[]',
    auto_high_potential_paths_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(character_id) REFERENCES characters(character_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS equipment_affixes (
    equipment_id TEXT NOT NULL,
    position_kind TEXT NOT NULL,
    slot_index INTEGER NOT NULL,
    stat_id TEXT NOT NULL,
    value REAL NOT NULL,
    unit TEXT NOT NULL,
    is_transmuted INTEGER NOT NULL DEFAULT 0,
    is_recommended INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(equipment_id, position_kind, slot_index),
    FOREIGN KEY(equipment_id) REFERENCES equipments(equipment_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS equipment_transmute_history (
    record_id TEXT PRIMARY KEY,
    equipment_id TEXT NOT NULL,
    operation_type TEXT NOT NULL,
    library_id TEXT NOT NULL,
    slot_index INTEGER NOT NULL,
    previous_stat_id TEXT,
    rolled_stat_id TEXT NOT NULL,
    rolled_value REAL NOT NULL,
    kept INTEGER NOT NULL,
    occurred_at TEXT NOT NULL,
    FOREIGN KEY(equipment_id) REFERENCES equipments(equipment_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS equipment_revisions (
    revision_id TEXT PRIMARY KEY,
    equipment_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    previous_revision_id TEXT,
    reason TEXT NOT NULL,
    snapshot_payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(equipment_id) REFERENCES equipments(equipment_id) ON DELETE CASCADE,
    FOREIGN KEY(character_id) REFERENCES characters(character_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS loadouts (
    loadout_id TEXT PRIMARY KEY,
    character_id TEXT NOT NULL,
    name TEXT NOT NULL,
    path_id TEXT NOT NULL,
    sub_build_id TEXT,
    martial_art_main_id TEXT NOT NULL,
    martial_art_sub_id TEXT NOT NULL,
    scene TEXT NOT NULL,
    role_priority INTEGER NOT NULL DEFAULT 1,
    priority_weight REAL NOT NULL DEFAULT 1.0,
    inner_ways_json TEXT NOT NULL DEFAULT '[]',
    bow_set_type TEXT,
    pinned_slots_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(character_id) REFERENCES characters(character_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS loadout_slots (
    loadout_id TEXT NOT NULL,
    slot_key TEXT NOT NULL,
    equipment_id TEXT NOT NULL,
    selected_set_id TEXT,
    PRIMARY KEY(loadout_id, slot_key),
    UNIQUE(loadout_id, equipment_id),
    FOREIGN KEY(loadout_id) REFERENCES loadouts(loadout_id) ON DELETE CASCADE,
    FOREIGN KEY(equipment_id) REFERENCES equipments(equipment_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS base_stat_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    character_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    bound_loadout_id TEXT,
    observed_panel_json TEXT NOT NULL DEFAULT '{}',
    derived_base_panel_json TEXT NOT NULL DEFAULT '{}',
    captured_at TEXT NOT NULL,
    FOREIGN KEY(character_id) REFERENCES characters(character_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS resource_balances (
    character_id TEXT NOT NULL,
    resource_code TEXT NOT NULL,
    tier_scope TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity >= 0),
    safety_floor INTEGER NOT NULL DEFAULT 0 CHECK(safety_floor >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY(character_id, resource_code, tier_scope),
    FOREIGN KEY(character_id) REFERENCES characters(character_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS cultivation_sessions (
    session_id TEXT PRIMARY KEY,
    character_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('ACTIVE', 'CLOSED')),
    goal_summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    closed_at TEXT,
    closed_reason TEXT,
    FOREIGN KEY(character_id) REFERENCES characters(character_id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_session_per_character
ON cultivation_sessions(character_id)
WHERE status = 'ACTIVE';

CREATE TABLE IF NOT EXISTS session_budget_caps (
    session_id TEXT NOT NULL,
    resource_code TEXT NOT NULL,
    tier_scope TEXT NOT NULL,
    initial_budget INTEGER NOT NULL CHECK(initial_budget >= 0),
    spent_in_session INTEGER NOT NULL DEFAULT 0 CHECK(spent_in_session >= 0),
    PRIMARY KEY(session_id, resource_code, tier_scope),
    FOREIGN KEY(session_id) REFERENCES cultivation_sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS action_cost_quotes (
    quote_id TEXT PRIMARY KEY,
    character_id TEXT NOT NULL,
    source TEXT NOT NULL,
    equipment_id TEXT,
    applicable_equipment_revision_id TEXT,
    rule_id TEXT,
    server TEXT NOT NULL,
    game_version TEXT NOT NULL,
    current_tier INTEGER NOT NULL,
    rarity TEXT NOT NULL,
    slot_type TEXT NOT NULL,
    target_slot_index INTEGER,
    operation_type TEXT NOT NULL,
    costs_json TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    FOREIGN KEY(character_id) REFERENCES characters(character_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS decision_plans (
    plan_id TEXT PRIMARY KEY,
    character_id TEXT NOT NULL,
    session_id TEXT,
    loadout_id TEXT,
    state_version INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('ACTIVE', 'STALE', 'SUPERSEDED')),
    summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY(character_id) REFERENCES characters(character_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS action_feedbacks (
    feedback_id TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    character_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    attribution_mode TEXT NOT NULL,
    target_session_id TEXT,
    plan_id TEXT,
    notes TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL,
    receipt_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(character_id) REFERENCES characters(character_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id TEXT PRIMARY KEY,
    character_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(character_id) REFERENCES characters(character_id) ON DELETE CASCADE
);
"""

V2_ACTION_FEEDBACK_BACKFILL_SQL = """
UPDATE action_feedbacks
SET target_equipment_id = json_extract(receipt_json, '$.updated_equipment_id')
WHERE target_equipment_id IS NULL
  AND json_valid(receipt_json)
  AND json_extract(receipt_json, '$.updated_equipment_id') IS NOT NULL;
"""

V2_ACTION_FEEDBACK_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_action_feedbacks_char_eq
ON action_feedbacks(character_id, target_equipment_id);
"""


def _apply_v2_action_feedback_metadata(conn: sqlite3.Connection) -> None:
    """Schema-aware v2 upgrade supporting both 1dde046 (11-col) and d3258a8 (13-col) v1 DBs."""
    cols = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(action_feedbacks);").fetchall()
    }
    if "request_fingerprint" not in cols:
        conn.execute(
            "ALTER TABLE action_feedbacks ADD COLUMN request_fingerprint TEXT NOT NULL DEFAULT '';"
        )
    if "target_equipment_id" not in cols:
        conn.execute("ALTER TABLE action_feedbacks ADD COLUMN target_equipment_id TEXT;")
    for stmt in _split_sql_statements(V2_ACTION_FEEDBACK_BACKFILL_SQL):
        conn.execute(stmt)
    for stmt in _split_sql_statements(V2_ACTION_FEEDBACK_INDEX_SQL):
        conn.execute(stmt)


def apply_v1_shape_ddl(
    conn: sqlite3.Connection, *, variant: Literal["1dde046", "d3258a8"]
) -> None:
    """Create an isolated v1 schema matching either 1dde046 (11-col) or d3258a8 (13-col)."""
    for stmt in _split_sql_statements(V1_INITIAL_SCHEMA_SQL):
        conn.execute(stmt)
    if variant == "d3258a8":
        conn.execute(
            "ALTER TABLE action_feedbacks ADD COLUMN request_fingerprint TEXT NOT NULL DEFAULT '';"
        )
        conn.execute("ALTER TABLE action_feedbacks ADD COLUMN target_equipment_id TEXT;")


def execute_migration_in_conn(conn: sqlite3.Connection, migration: Migration) -> None:
    """Execute a migration's Python hook and/or SQL statements inside an active transaction."""
    if migration.apply_fn is not None:
        migration.apply_fn(conn)
    if migration.sql.strip():
        for statement in _split_sql_statements(migration.sql):
            conn.execute(statement)


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version=1,
        description="Initial Sprint 1.2 normalized schema with WAL, budgets, quotes, and audit",
        sql=V1_INITIAL_SCHEMA_SQL,
    ),
    Migration(
        version=2,
        description="Add action_feedbacks request_fingerprint and target_equipment_id backfill",
        apply_fn=_apply_v2_action_feedback_metadata,
    ),
)

LATEST_SCHEMA_VERSION: int = MIGRATIONS[-1].version


def apply_post_restore_data_backfills(conn: sqlite3.Connection, *, from_version: int) -> None:
    """Apply forward data backfills when restoring a backup older than LATEST_SCHEMA_VERSION."""
    if from_version < 2:
        for stmt in _split_sql_statements(V2_ACTION_FEEDBACK_BACKFILL_SQL):
            conn.execute(stmt)


def _read_current_version(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations';"
    ).fetchone()
    if row is None:
        return 0
    ver_row = conn.execute(
        "SELECT COALESCE(MAX(version), 0) AS ver FROM schema_migrations;"
    ).fetchone()
    return int(ver_row["ver"]) if ver_row is not None else 0


def get_schema_version(db_path: Path) -> int:
    """Return the highest applied migration version (0 if uninitialized)."""
    if not db_path.exists():
        return 0
    conn = open_sqlite_connection(db_path)
    try:
        return _read_current_version(conn)
    finally:
        conn.close()


def _create_hot_snapshot(db_path: Path, snapshot_path: Path) -> Path:
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    src_conn = open_sqlite_connection(db_path)
    dst_conn = sqlite3.connect(str(snapshot_path))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return snapshot_path


def apply_migrations(
    db_path: Path,
    *,
    backup_dir: Path | None = None,
    migrations: Sequence[Migration] = MIGRATIONS,
) -> MigrationResult:
    """Apply pending SQLite migrations, taking a hot pre-migration snapshot on upgrades."""
    ordered = sorted(migrations, key=lambda m: m.version)
    existed_before = db_path.exists() and db_path.stat().st_size > 0
    conn = open_sqlite_connection(db_path)
    try:
        current_version = _read_current_version(conn)
    finally:
        conn.close()

    pending = [m for m in ordered if m.version > current_version]
    if not pending:
        return MigrationResult(
            previous_version=current_version,
            current_version=current_version,
            applied_versions=(),
            pre_migration_snapshot_path=None,
        )

    snapshot_path: Path | None = None
    if existed_before and current_version > 0:
        target_version = pending[-1].version
        snap_root = backup_dir if backup_dir is not None else db_path.parent / "backups"
        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        snapshot_path = _create_hot_snapshot(
            db_path,
            snap_root / f"pre_migration_v{current_version}_to_v{target_version}_{ts}.db",
        )

    conn = open_sqlite_connection(db_path)
    applied: list[int] = []
    try:
        for migration in pending:
            with immediate_transaction(conn):
                execute_migration_in_conn(conn, migration)
                conn.execute(
                    "INSERT INTO schema_migrations(version, description, applied_at) "
                    "VALUES (?, ?, ?);",
                    (migration.version, migration.description, utc_now_iso()),
                )
            applied.append(migration.version)
        final_version = _read_current_version(conn)
    finally:
        conn.close()

    return MigrationResult(
        previous_version=current_version,
        current_version=final_version,
        applied_versions=tuple(applied),
        pre_migration_snapshot_path=snapshot_path,
    )


def _split_sql_statements(script: str) -> list[str]:
    """Split a multi-statement SQL string into individual executable statements."""
    statements: list[str] = []
    buffer: list[str] = []
    for line in script.splitlines():
        buffer.append(line)
        candidate = "\n".join(buffer).strip()
        if candidate and sqlite3.complete_statement(candidate):
            statements.append(candidate)
            buffer = []
    tail = "\n".join(buffer).strip()
    if tail:
        statements.append(tail)
    return statements
