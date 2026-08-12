from pathlib import Path

from pipeline import main
from src.db import get_connection, init_db

FIXTURES = Path(__file__).parent / "fixtures"


def test_cli_selected_database_is_isolated_fixture_e2e(tmp_path):
    selected = tmp_path / "selected.db"
    untouched = tmp_path / "untouched.db"
    init_db(untouched)

    assert main(["--db", str(selected), "init-db"]) == 0
    assert main(["--db", str(selected), "index", "--target", str(FIXTURES)]) == 0
    assert main(["--db", str(selected), "scan", "--target", str(FIXTURES)]) == 0
    assert main(["--db", str(selected), "stats"]) == 0
    assert main(["--db", str(selected), "candidates", "--min-score", "7"]) == 0

    with get_connection(selected) as connection:
        counts = tuple(
            connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("files", "symbols", "chunks", "signals", "candidates")
        )
    with get_connection(untouched) as connection:
        untouched_counts = tuple(
            connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("files", "symbols", "chunks", "signals", "candidates")
        )

    assert counts == (3, 10, 10, 6, 3)
    assert untouched_counts == (0, 0, 0, 0, 0)
