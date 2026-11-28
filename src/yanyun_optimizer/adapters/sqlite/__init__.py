"""SQLite WAL persistence adapter (isolated from domain/rules/calculator/optimizer/planner)."""

from yanyun_optimizer.adapters.sqlite.backup import (
    LOCAL_ONLY_RESTORE_WARNING,
    RestoreResult,
    create_sqlite_hot_backup,
    export_logical_json,
    restore_logical_json,
)
from yanyun_optimizer.adapters.sqlite.connection import (
    immediate_transaction,
    open_sqlite_connection,
    read_snapshot_transaction,
)
from yanyun_optimizer.adapters.sqlite.migrations import (
    LATEST_SCHEMA_VERSION,
    Migration,
    MigrationResult,
    apply_migrations,
    get_schema_version,
)
from yanyun_optimizer.adapters.sqlite.repository import SqliteCharacterRepository

__all__ = [
    "LATEST_SCHEMA_VERSION",
    "LOCAL_ONLY_RESTORE_WARNING",
    "Migration",
    "MigrationResult",
    "RestoreResult",
    "SqliteCharacterRepository",
    "apply_migrations",
    "create_sqlite_hot_backup",
    "export_logical_json",
    "get_schema_version",
    "immediate_transaction",
    "open_sqlite_connection",
    "read_snapshot_transaction",
    "restore_logical_json",
]
