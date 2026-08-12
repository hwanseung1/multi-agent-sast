import sqlite3

from src.db import get_connection, init_db


def test_init_db_creates_tables_and_enables_foreign_keys(tmp_path):
    database = tmp_path / "test.db"
    init_db(database)
    with get_connection(database) as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert {"files", "symbols", "chunks", "signals", "candidates", "agent_runs", "findings"} <= tables
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_foreign_key_is_enforced(tmp_path):
    database = tmp_path / "test.db"
    init_db(database)
    with get_connection(database) as connection:
        try:
            connection.execute(
                "INSERT INTO symbols(file_id,name,kind,start_line,end_line) VALUES(999,'x','function',1,1)"
            )
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("foreign key constraint was not enforced")
