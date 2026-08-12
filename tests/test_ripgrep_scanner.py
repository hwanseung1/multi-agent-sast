from pathlib import Path

from src.analyzers.ripgrep_scanner import scan
from src.db import get_connection, init_db
from src.indexer.ctags_indexer import index_repository
from src.indexer.tree_sitter_chunker import chunk_repository

FIXTURES = Path(__file__).parent / "fixtures"


def test_ripgrep_signals_are_chunk_linked_and_idempotent(tmp_path):
    database = tmp_path / "test.db"
    init_db(database)
    with get_connection(database) as connection:
        index_repository(connection, FIXTURES)
        chunk_repository(connection, FIXTURES)
        first = scan(connection, FIXTURES)
        count = connection.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
        second = scan(connection, FIXTURES)
        assert first["inserted"] >= 3
        assert second["inserted"] == 0
        assert connection.execute("SELECT COUNT(*) FROM signals").fetchone()[0] == count
        assert connection.execute("SELECT COUNT(*) FROM signals WHERE chunk_id IS NULL").fetchone()[0] == 0
        assert {row[0] for row in connection.execute("SELECT rule_id FROM signals")} >= {"rg-strcpy", "rg-memcpy", "rg-system"}
