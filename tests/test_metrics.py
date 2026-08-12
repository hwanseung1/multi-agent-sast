import json

import pytest

from pipeline import main
from src.db import get_connection, init_db
from src.metrics import collect_repository_metrics


def _seed_metrics_database(database):
    init_db(database)
    with get_connection(database) as connection:
        connection.execute("INSERT INTO files VALUES(1,'/x.c','C',1,'hash')")
        connection.executemany(
            "INSERT INTO symbols VALUES(?,?,?,?,?,?,?)",
            [
                (1, 1, "a", "function", None, 1, 2),
                (2, 1, "b", "function", None, 3, 4),
            ],
        )
        connection.executemany(
            "INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?)",
            [
                (1, 1, 1, "function_definition", 1, 2, "h1", 100),
                (2, 1, 2, "function_definition", 3, 4, "h2", 50),
                (3, 1, None, "function_definition", 5, 6, "h3", 50),
            ],
        )
        connection.execute(
            "INSERT INTO signals VALUES(1,1,1,'ripgrep','rule','memory',1,'high','x')"
        )
        connection.executemany(
            "INSERT INTO candidates(chunk_id,category,risk_score) VALUES(?,?,?)",
            [(1, "memory", 8), (1, "integer_logic", 6), (2, "dataflow", 7)],
        )
        connection.commit()


def test_repository_metrics_counts_deduplicate_tokens_and_apply_threshold(tmp_path):
    database = tmp_path / "metrics.db"
    _seed_metrics_database(database)

    with get_connection(database) as connection:
        metrics = collect_repository_metrics(connection, min_score=7)

    assert metrics["repository"] == {"files": 1, "symbols": 2, "function_chunks": 3}
    assert metrics["token_estimate"]["total_chunk_estimated_tokens"] == 200
    assert metrics["static_analysis"] == {
        "signals": 1,
        "candidates": 3,
        "unique_candidate_chunks": 2,
        "high_risk_candidates": 2,
        "unique_high_risk_chunks": 2,
    }
    assert metrics["candidate_category"] == {
        "memory": {"candidate_count": 1, "high_risk_count": 1},
        "dataflow": {"candidate_count": 1, "high_risk_count": 1},
        "integer_logic": {"candidate_count": 1, "high_risk_count": 0},
    }
    reduction = metrics["reduction"]
    # chunk 1 has two categories, but its 100 estimated tokens are counted once.
    assert reduction["candidate_token_estimate"] == 150
    assert reduction["high_risk_token_estimate"] == 150
    assert reduction["candidate_chunk_reduction_ratio"] == pytest.approx(1 / 3)
    assert reduction["high_risk_chunk_reduction_ratio"] == pytest.approx(1 / 3)
    assert reduction["candidate_token_reduction_ratio"] == pytest.approx(0.25)
    assert reduction["high_risk_token_reduction_ratio"] == pytest.approx(0.25)

    with get_connection(database) as connection:
        stricter = collect_repository_metrics(connection, min_score=9)
    assert stricter["static_analysis"]["high_risk_candidates"] == 0
    assert stricter["reduction"]["high_risk_token_estimate"] == 0


def test_empty_database_metrics_avoid_zero_division(tmp_path):
    database = tmp_path / "empty.db"
    init_db(database)
    with get_connection(database) as connection:
        metrics = collect_repository_metrics(connection)

    assert metrics["repository"]["function_chunks"] == 0
    assert metrics["token_estimate"]["total_chunk_estimated_tokens"] == 0
    assert all(value == 0 for value in metrics["reduction"].values())


def test_metrics_cli_uses_only_selected_db_and_writes_json(tmp_path, capsys):
    selected = tmp_path / "selected.db"
    other = tmp_path / "other.db"
    output = tmp_path / "output" / "metrics.json"
    _seed_metrics_database(selected)
    init_db(other)

    with get_connection(selected) as connection:
        before = tuple(
            connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("files", "symbols", "chunks", "signals", "candidates")
        )
    assert main(["--db", str(selected), "metrics", "--min-score", "7", "--json", str(output)]) == 0
    stdout = capsys.readouterr().out
    payload = json.loads(output.read_text(encoding="utf-8"))

    assert "files: 1" in stdout
    assert payload["repository"]["function_chunks"] == 3
    assert payload["static_analysis"]["candidates"] == 3
    with get_connection(selected) as connection:
        after = tuple(
            connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("files", "symbols", "chunks", "signals", "candidates")
        )
    with get_connection(other) as connection:
        assert connection.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
    assert after == before
