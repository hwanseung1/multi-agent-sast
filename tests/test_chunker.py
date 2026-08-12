from pathlib import Path

from src.db import get_connection, init_db
from src.indexer.ctags_indexer import index_repository

FIXTURES = Path(__file__).parent / "fixtures"


def test_fixture_indexing_is_semantic_and_idempotent(tmp_path):
    database = tmp_path / "test.db"
    init_db(database)
    with get_connection(database) as connection:
        index_repository(connection, FIXTURES)
        from src.indexer.tree_sitter_chunker import chunk_repository
        chunk_repository(connection, FIXTURES)
        first = tuple(
            connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("files", "symbols", "chunks")
        )
        chunk_repository(connection, FIXTURES)
        index_repository(connection, FIXTURES)
        second = tuple(
            connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("files", "symbols", "chunks")
        )
        assert first == second
        assert first[0] == 3
        assert first[1] >= 10
        assert first[2] == 10
        assert connection.execute(
            "SELECT COUNT(*) FROM chunks WHERE symbol_id IS NOT NULL"
        ).fetchone()[0] == 10
        assert connection.execute(
            "SELECT MIN(token_estimate) FROM chunks"
        ).fetchone()[0] > 0
