import shutil
from pathlib import Path

import pytest

from src.analyzers.semgrep_scanner import scan
from src.db import get_connection, init_db
from src.indexer.ctags_indexer import index_repository
from src.indexer.tree_sitter_chunker import chunk_repository

FIXTURES = Path(__file__).parent / "fixtures"


def test_missing_semgrep_is_nonfatal(tmp_path, monkeypatch):
    database = tmp_path / "test.db"
    init_db(database)
    monkeypatch.setattr("src.analyzers.semgrep_scanner.shutil.which", lambda _: None)
    with get_connection(database) as connection:
        assert scan(connection, FIXTURES)["available"] is False


@pytest.mark.skipif(shutil.which("semgrep") is None, reason="Semgrep is not installed")
def test_local_semgrep_rules_detect_fixture(tmp_path):
    database = tmp_path / "test.db"
    init_db(database)
    with get_connection(database) as connection:
        index_repository(connection, FIXTURES)
        chunk_repository(connection, FIXTURES)
        result = scan(connection, FIXTURES)
        assert result["hits"] >= 3
        assert connection.execute("SELECT COUNT(*) FROM signals WHERE tool='semgrep'").fetchone()[0] >= 3
