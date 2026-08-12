"""SQLite connection and schema initialization helpers."""

from __future__ import annotations

import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "storage" / "sast.db"
SCHEMA_PATH = PROJECT_ROOT / "schema.sql"


def get_connection(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Open the project database and enable referential integrity."""
    path = Path(db_path).expanduser().resolve() if db_path else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db(db_path: str | Path | None = None) -> Path:
    """Create all Phase 1A/1B tables without deleting existing data."""
    path = Path(db_path).expanduser().resolve() if db_path else DEFAULT_DB_PATH
    with get_connection(path) as connection:
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    return path
