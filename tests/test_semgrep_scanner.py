import shutil
from pathlib import Path

import pytest

from src.analyzers.semgrep_scanner import _command, scan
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


def test_repository_mode_passes_one_directory_and_suffix_filters():
    command = _command("semgrep", FIXTURES.resolve(), Path("rules/c_security.yml").resolve(), "repository")
    assert command[-1] == str(FIXTURES.resolve())
    assert "--no-git-ignore" in command
    assert command.count("--include") == 4
    assert not any(str(path.resolve()) in command for path in FIXTURES.glob("*.c"))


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
