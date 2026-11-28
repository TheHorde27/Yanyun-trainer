"""SQLite hot backup and logical JSON export/restore with local-only acknowledgement."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from yanyun_optimizer.adapters.sqlite.connection import (
    immediate_transaction,
    open_sqlite_connection,
)
from yanyun_optimizer.adapters.sqlite.migrations import (
    LATEST_SCHEMA_VERSION,
    apply_migrations,
    get_schema_version,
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
    """Export all local persistent tables to a deterministic logical JSON dictionary."""
    conn = open_sqlite_connection(db_path)
    try:
        schema_ver = get_schema_version(db_path)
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


def restore_logical_json(
    db_path: Path,
    payload: Mapping[str, Any],
    *,
    acknowledge_local_only: bool,
    backup_dir: Path | None = None,
) -> RestoreResult:
    """Atomically restore a logical JSON export into `db_path` (AC-010).

    Requires `acknowledge_local_only=True`; creates a pre-restore SQLite hot snapshot
    when overwriting an existing database.
    """
    if not acknowledge_local_only:
        raise BackupRestoreAcknowledgementError(
            code="ACKNOWLEDGE_LOCAL_ONLY_REQUIRED",
            message=(
                "Restoring a backup requires acknowledge_local_only=True: "
                + LOCAL_ONLY_RESTORE_WARNING
            ),
        )

    if payload.get("backup_format_version") != BACKUP_FORMAT_VERSION:
        raise DomainError(
            code="UNSUPPORTED_BACKUP_FORMAT",
            message=f"Unsupported backup_format_version: {payload.get('backup_format_version')}",
        )
    tables_obj = payload.get("tables")
    if not isinstance(tables_obj, Mapping):
        raise DomainError(
            code="INVALID_BACKUP_PAYLOAD",
            message="Backup payload is missing 'tables' object.",
        )

    schema_ver = payload.get("schema_version")
    if isinstance(schema_ver, int) and schema_ver > LATEST_SCHEMA_VERSION:
        raise DomainError(
            code="BACKUP_SCHEMA_TOO_NEW",
            message=(
                f"Backup schema_version {schema_ver} is newer than supported "
                f"{LATEST_SCHEMA_VERSION}."
            ),
        )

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
    counts: dict[str, int] = {}
    try:
        with immediate_transaction(conn):
            for table in reversed(EXPORT_TABLE_ORDER):
                conn.execute(f"DELETE FROM {table};")

            for table in EXPORT_TABLE_ORDER:
                raw_rows = tables_obj.get(table, [])
                if not isinstance(raw_rows, list):
                    raise DomainError(
                        code="INVALID_BACKUP_TABLE",
                        message=f"Table '{table}' in backup payload must be a list.",
                    )
                if not raw_rows:
                    counts[table] = 0
                    continue
                valid_cols = {
                    str(col_row["name"])
                    for col_row in conn.execute(f"PRAGMA table_info({table});").fetchall()
                }
                for row_data in raw_rows:
                    if not isinstance(row_data, Mapping):
                        raise DomainError(
                            code="INVALID_BACKUP_ROW",
                            message=f"Row in table '{table}' must be an object.",
                        )
                    cols = [c for c in row_data if c in valid_cols]
                    placeholders = ", ".join("?" for _ in cols)
                    col_list = ", ".join(cols)
                    conn.execute(
                        f"INSERT INTO {table} ({col_list}) VALUES ({placeholders});",
                        tuple(row_data[c] for c in cols),
                    )
                counts[table] = len(raw_rows)
    finally:
        conn.close()

    return RestoreResult(
        restored_table_counts=counts,
        pre_restore_snapshot_path=pre_restore_snapshot,
        warning=LOCAL_ONLY_RESTORE_WARNING,
    )
