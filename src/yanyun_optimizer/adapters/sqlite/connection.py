"""SQLite connection configuration enforcing WAL mode, foreign keys, and atomic transactions."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def open_sqlite_connection(db_path: Path) -> sqlite3.Connection:
    """Open a local SQLite connection with WAL, foreign_keys=ON, and manual transaction control."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), isolation_level=None, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def immediate_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a single atomic SQLite BEGIN IMMEDIATE transaction with automatic rollback on error."""
    conn.execute("BEGIN IMMEDIATE;")
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise
    else:
        if conn.in_transaction:
            conn.execute("COMMIT;")


@contextmanager
def read_snapshot_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a read-only SQLite transaction so all SELECTs read from one consistent snapshot."""
    conn.execute("BEGIN DEFERRED;")
    try:
        yield conn
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK;")
