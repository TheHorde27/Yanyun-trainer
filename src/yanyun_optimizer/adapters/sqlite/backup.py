"""SQLite hot backup and logical JSON export/restore with strict integrity validation."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from yanyun_optimizer.adapters.sqlite.connection import (
    immediate_transaction,
    open_sqlite_connection,
    read_snapshot_transaction,
)
from yanyun_optimizer.adapters.sqlite.migrations import (
    LATEST_SCHEMA_VERSION,
    MIGRATIONS,
    apply_migrations,
    apply_post_restore_data_backfills,
    apply_v1_shape_ddl,
    execute_migration_in_conn,
)
from yanyun_optimizer.domain.errors import BackupRestoreAcknowledgementError, DomainError
from yanyun_optimizer.domain.ids import utc_now_iso

BACKUP_FORMAT_VERSION = "1.0.0"

LOCAL_ONLY_RESTORE_WARNING = (
    "仅还原本地软件记录，无法撤销游戏内已发生的装备培养、分解或材料消耗操作。"
)

# Parent-before-child insertion order (reverse for deletion)
EXPORT_TABLE_ORDER: tuple[str, ...] = (
    "characters",
    "equipments",
    "equipment_affixes",
    "equipment_transmute_history",
    "equipment_revisions",
    "loadouts",
    "loadout_slots",
    "base_stat_snapshots",
    "resource_balances",
    "cultivation_sessions",
    "session_budget_caps",
    "action_cost_quotes",
    "decision_plans",
    "action_feedbacks",
    "audit_events",
)

REQUIRED_TABLES_BY_SCHEMA_VERSION: dict[int, tuple[str, ...]] = {
    1: EXPORT_TABLE_ORDER,
    2: EXPORT_TABLE_ORDER,
}

V1_D3258A8_EXTRA_FEEDBACK_COLS: frozenset[str] = frozenset(
    {"request_fingerprint", "target_equipment_id"}
)


def _detect_v1_feedback_variant(
    tables_obj: Mapping[str, Any],
) -> Literal["1dde046", "d3258a8"]:
    """Detect whether a schema_version=1 backup uses the 1dde046 (11-col) or d3258a8 (13-col)."""
    raw_rows = tables_obj["action_feedbacks"]
    if not isinstance(raw_rows, list) or not raw_rows:
        return "1dde046"

    observed_shapes: set[frozenset[str]] = set()
    for row_data in raw_rows:
        if not isinstance(row_data, Mapping) or not row_data:
            return "1dde046"
        extra_present = frozenset(set(row_data.keys()) & V1_D3258A8_EXTRA_FEEDBACK_COLS)
        if extra_present not in {frozenset(), V1_D3258A8_EXTRA_FEEDBACK_COLS}:
            raise DomainError(
                code="INCONSISTENT_V1_BACKUP_SCHEMA",
                message=(
                    "v1 backup action_feedbacks rows must match either the 1dde046 shape "
                    "(neither request_fingerprint nor target_equipment_id) or the d3258a8 "
                    "shape (both columns present)."
                ),
            )
        observed_shapes.add(extra_present)

    if len(observed_shapes) > 1:
        raise DomainError(
            code="INCONSISTENT_V1_BACKUP_SCHEMA",
            message=(
                "v1 backup mixes 1dde046 and d3258a8 action_feedbacks row shapes in one payload."
            ),
        )
    only_shape = next(iter(observed_shapes))
    return "d3258a8" if only_shape == V1_D3258A8_EXTRA_FEEDBACK_COLS else "1dde046"


@dataclass(frozen=True)
class RestoreResult:
    """Summary returned after restoring a logical JSON backup."""

    restored_table_counts: dict[str, int]
    pre_restore_snapshot_path: Path | None
    warning: str


def create_sqlite_hot_backup(db_path: Path, backup_path: Path) -> Path:
    """Create a consistent hot SQLite backup using sqlite3.Connection.backup()."""
    if not db_path.exists():
        raise DomainError(
            code="BACKUP_SOURCE_NOT_FOUND",
            message=f"Source SQLite database does not exist: {db_path}",
        )
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    src_conn = open_sqlite_connection(db_path)
    dst_conn = sqlite3.connect(str(backup_path))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return backup_path


def export_logical_json(db_path: Path) -> dict[str, Any]:
    """Export schema_version and all local tables from a single consistent read snapshot."""
    conn = open_sqlite_connection(db_path)
    try:
        with read_snapshot_transaction(conn):
            ver_row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS ver FROM schema_migrations;"
            ).fetchone()
            schema_ver = int(ver_row["ver"]) if ver_row is not None else 0
            tables: dict[str, list[dict[str, Any]]] = {}
            for table in EXPORT_TABLE_ORDER:
                rows = conn.execute(f"SELECT * FROM {table};").fetchall()
                tables[table] = [dict(row) for row in rows]
        return {
            "backup_format_version": BACKUP_FORMAT_VERSION,
            "schema_version": schema_ver,
            "exported_at": utc_now_iso(),
            "local_only_notice": LOCAL_ONLY_RESTORE_WARNING,
            "tables": tables,
        }
    finally:
        conn.close()


def _load_rows_into_conn(
    conn: sqlite3.Connection,
    tables_obj: Mapping[str, Any],
    required_tables: tuple[str, ...],
) -> dict[str, int]:
    """Validate every row against table metadata and insert inside an active transaction."""
    counts: dict[str, int] = {}
    for table in reversed(required_tables):
        conn.execute(f"DELETE FROM {table};")

    for table in required_tables:
        raw_rows = tables_obj[table]
        if not isinstance(raw_rows, list):
            raise DomainError(
                code="INVALID_BACKUP_TABLE",
                message=f"Table '{table}' in backup payload must be a list.",
            )
        col_rows = conn.execute(f"PRAGMA table_info({table});").fetchall()
        valid_cols = {str(c["name"]) for c in col_rows}
        required_cols = {
            str(c["name"])
            for c in col_rows
            if int(c["notnull"]) == 1 and c["dflt_value"] is None
        }
        for row_idx, row_data in enumerate(raw_rows):
            if not isinstance(row_data, Mapping):
                raise DomainError(
                    code="INVALID_BACKUP_ROW",
                    message=f"Row {row_idx} in table '{table}' must be a JSON object.",
                )
            if not row_data:
                raise DomainError(
                    code="EMPTY_BACKUP_ROW",
                    message=f"Row {row_idx} in table '{table}' cannot be an empty object.",
                )
            unknown_cols = sorted(set(row_data.keys()) - valid_cols)
            if unknown_cols:
                raise DomainError(
                    code="UNKNOWN_BACKUP_COLUMN",
                    message=(
                        f"Row {row_idx} in table '{table}' contains unknown columns: "
                        f"{unknown_cols}."
                    ),
                )
            missing_req = sorted(required_cols - set(row_data.keys()))
            if missing_req:
                raise DomainError(
                    code="MISSING_REQUIRED_BACKUP_COLUMN",
                    message=(
                        f"Row {row_idx} in table '{table}' is missing required NOT NULL "
                        f"columns: {missing_req}."
                    ),
                )
            cols = list(row_data.keys())
            placeholders = ", ".join("?" for _ in cols)
            col_list = ", ".join(cols)
            try:
                conn.execute(
                    f"INSERT INTO {table} ({col_list}) VALUES ({placeholders});",
                    tuple(row_data[c] for c in cols),
                )
            except (sqlite3.IntegrityError, sqlite3.OperationalError) as exc:
                raise DomainError(
                    code="INVALID_BACKUP_CONSTRAINTS",
                    message=(
                        f"Constraint/type violation restoring table '{table}' row {row_idx}: {exc}"
                    ),
                ) from exc
        counts[table] = len(raw_rows)
    return counts


def _validate_backup_payload(payload: Mapping[str, Any]) -> tuple[int, tuple[str, ...]]:
    """Validate format, schema version, required tables, columns, and constraints in memory."""
    if payload.get("backup_format_version") != BACKUP_FORMAT_VERSION:
        raise DomainError(
            code="UNSUPPORTED_BACKUP_FORMAT",
            message=f"Unsupported backup_format_version: {payload.get('backup_format_version')}",
        )

    schema_ver = payload.get("schema_version")
    if isinstance(schema_ver, bool) or not isinstance(schema_ver, int) or schema_ver < 1:
        raise DomainError(
            code="INVALID_BACKUP_SCHEMA_VERSION",
            message=f"Backup schema_version must be a positive integer, got: {schema_ver!r}.",
        )
    if schema_ver > LATEST_SCHEMA_VERSION:
        raise DomainError(
            code="BACKUP_SCHEMA_TOO_NEW",
            message=(
                f"Backup schema_version {schema_ver} is newer than supported "
                f"{LATEST_SCHEMA_VERSION}."
            ),
        )
    required_tables = REQUIRED_TABLES_BY_SCHEMA_VERSION.get(schema_ver)
    if required_tables is None:
        raise DomainError(
            code="UNSUPPORTED_BACKUP_SCHEMA_VERSION",
            message=f"No restore definition registered for schema_version {schema_ver}.",
        )

    tables_obj = payload.get("tables")
    if not isinstance(tables_obj, Mapping):
        raise DomainError(
            code="INVALID_BACKUP_PAYLOAD",
            message="Backup payload is missing 'tables' object.",
        )

    present_tables = set(tables_obj.keys())
    required_set = set(required_tables)
    missing_tables = sorted(required_set - present_tables)
    if missing_tables:
        raise DomainError(
            code="MISSING_BACKUP_TABLES",
            message=f"Backup payload is missing required table(s): {missing_tables}.",
        )
    unknown_tables = sorted(present_tables - required_set)
    if unknown_tables:
        raise DomainError(
            code="UNKNOWN_BACKUP_TABLES",
            message=f"Backup payload contains unrecognized table(s): {unknown_tables}.",
        )

    # Dry-run full restore in an isolated :memory: SQLite DB before touching live db_path
    mem_conn = sqlite3.connect(":memory:", isolation_level=None)
    mem_conn.row_factory = sqlite3.Row
    mem_conn.execute("PRAGMA foreign_keys = ON;")
    try:
        if schema_ver == 1:
            v1_variant = _detect_v1_feedback_variant(tables_obj)
            apply_v1_shape_ddl(mem_conn, variant=v1_variant)
        else:
            for migration in MIGRATIONS:
                if migration.version <= schema_ver:
                    execute_migration_in_conn(mem_conn, migration)
        with immediate_transaction(mem_conn):
            _load_rows_into_conn(mem_conn, tables_obj, required_tables)
            bad_active = mem_conn.execute(
                "SELECT c.character_id, c.active_loadout_id FROM characters c "
                "LEFT JOIN loadouts l ON l.loadout_id = c.active_loadout_id "
                "WHERE c.active_loadout_id IS NOT NULL "
                "AND (l.loadout_id IS NULL OR l.character_id != c.character_id);"
            ).fetchone()
            if bad_active is not None:
                raise DomainError(
                    code="INVALID_BACKUP_CONSTRAINTS",
                    message=(
                        f"Character '{bad_active['character_id']}' references invalid or "
                        f"foreign active_loadout_id '{bad_active['active_loadout_id']}'."
                    ),
                )
            bad_slot = mem_conn.execute(
                "SELECT ls.loadout_id, ls.equipment_id FROM loadout_slots ls "
                "JOIN loadouts l ON l.loadout_id = ls.loadout_id "
                "JOIN equipments e ON e.equipment_id = ls.equipment_id "
                "WHERE l.character_id != e.character_id;"
            ).fetchone()
            if bad_slot is not None:
                raise DomainError(
                    code="INVALID_BACKUP_CONSTRAINTS",
                    message=(
                        f"Loadout '{bad_slot['loadout_id']}' references equipment "
                        f"'{bad_slot['equipment_id']}' owned by a different character."
                    ),
                )
        # Verify forward upgrade compatibility to LATEST_SCHEMA_VERSION in memory
        for migration in MIGRATIONS:
            if migration.version > schema_ver:
                try:
                    with immediate_transaction(mem_conn):
                        execute_migration_in_conn(mem_conn, migration)
                except (sqlite3.IntegrityError, sqlite3.OperationalError) as exc:
                    raise DomainError(
                        code="INVALID_BACKUP_UPGRADE",
                        message=(
                            f"Failed dry-run upgrade of backup schema v{schema_ver} "
                            f"to v{migration.version}: {exc}"
                        ),
                    ) from exc
    finally:
        mem_conn.close()

    return schema_ver, required_tables


def restore_logical_json(
    db_path: Path,
    payload: Mapping[str, Any],
    *,
    acknowledge_local_only: bool,
    backup_dir: Path | None = None,
) -> RestoreResult:
    """Validate and atomically restore a logical JSON export into `db_path` (AC-010).

    Validates format, schema version, required tables, columns, and FK/CHECK constraints
    before modifying or snapshotting `db_path`. Existing data stays intact on any error.
    """
    if not acknowledge_local_only:
        raise BackupRestoreAcknowledgementError(
            code="ACKNOWLEDGE_LOCAL_ONLY_REQUIRED",
            message=(
                "Restoring a backup requires acknowledge_local_only=True: "
                + LOCAL_ONLY_RESTORE_WARNING
            ),
        )

    schema_ver, required_tables = _validate_backup_payload(payload)
    tables_obj = payload["tables"]

    pre_restore_snapshot: Path | None = None
    if db_path.exists() and db_path.stat().st_size > 0:
        snap_root = backup_dir if backup_dir is not None else db_path.parent / "backups"
        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        pre_restore_snapshot = create_sqlite_hot_backup(
            db_path,
            snap_root / f"pre_restore_{ts}.db",
        )

    apply_migrations(db_path, backup_dir=backup_dir)

    conn = open_sqlite_connection(db_path)
    try:
        with immediate_transaction(conn):
            counts = _load_rows_into_conn(conn, tables_obj, required_tables)
            apply_post_restore_data_backfills(conn, from_version=schema_ver)
    finally:
        conn.close()

    return RestoreResult(
        restored_table_counts=counts,
        pre_restore_snapshot_path=pre_restore_snapshot,
        warning=LOCAL_ONLY_RESTORE_WARNING,
    )
