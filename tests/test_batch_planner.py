import json

import pytest

from pipeline import main
from src.batching import build_batch_plan
from src.db import get_connection, init_db


def _seed_batch_database(database):
    init_db(database)
    with get_connection(database) as connection:
        connection.execute("INSERT INTO files VALUES(1,'/repo/x.c','C',1,'hash')")
        connection.executemany(
            "INSERT INTO symbols VALUES(?,?,?,?,?,?,?)",
            [(index, 1, f"fn{index}", "function", None, index, index) for index in range(1, 6)],
        )
        connection.executemany(
            "INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?)",
            [
                (1, 1, 1, "function_definition", 1, 1, "h1", 100),
                (2, 1, 2, "function_definition", 2, 2, "h2", 80),
                (3, 1, 3, "function_definition", 3, 3, "h3", 70),
                (4, 1, 4, "function_definition", 4, 4, "h4", 60),
                (5, 1, 5, "function_definition", 5, 5, "h5", 50),
            ],
        )
        connection.executemany(
            "INSERT INTO candidates(id,chunk_id,category,risk_score) VALUES(?,?,?,?)",
            [
                (11, 1, "memory", 9),
                (12, 1, "integer_logic", 8),
                (21, 2, "dataflow", 9),
                (31, 3, "memory", 8),
                (41, 4, "integer_logic", 7),
                (51, 5, "memory", 6),
            ],
        )
        connection.commit()


def test_grouping_filtering_risk_sort_and_greedy_balance(tmp_path):
    database = tmp_path / "batches.db"
    _seed_batch_database(database)
    with get_connection(database) as connection:
        plan = build_batch_plan(connection, min_score=7)

    items = plan["items"]
    assert [item["chunk_id"] for item in items] == [1, 2, 3, 4]
    assert items[0]["candidate_ids"] == [11, 12]
    assert items[0]["categories"] == ["memory", "integer_logic"]
    assert items[0]["max_risk_score"] == 9
    assert items[0]["token_estimate"] == 100
    assert items[0]["file"] == "/repo/x.c"
    assert items[0]["symbol"] == "fn1"

    batches = plan["batches"]
    assert len(batches) == 3
    # Sorted sizes 100, 80, 70 seed batches; the 60-token item joins batch 3.
    assert [[item["chunk_id"] for item in batch["items"]] for batch in batches] == [
        [1], [2], [3, 4]
    ]
    chunk_ids = [item["chunk_id"] for batch in batches for item in batch["items"]]
    assert len(chunk_ids) == len(set(chunk_ids)) == 4
    assert [batch["estimated_tokens"] for batch in batches] == [100, 80, 130]
    assert sum(batch["estimated_tokens"] for batch in batches) == 310


def test_batch_summaries_and_deterministic_result(tmp_path):
    database = tmp_path / "batches.db"
    _seed_batch_database(database)
    with get_connection(database) as connection:
        first = build_batch_plan(connection, 7)
        second = build_batch_plan(connection, 7)

    assert first == second
    assert first["batches"][0]["candidate_count"] == 2
    assert first["batches"][0]["category_counts"] == {
        "memory": 1, "dataflow": 0, "integer_logic": 1
    }
    assert first["batches"][2]["candidate_count"] == 2
    assert first["batches"][2]["average_risk_score"] == pytest.approx(7.5)
    summary = first["summary"]
    assert summary["total_high_risk_candidates"] == 5
    assert summary["total_unique_high_risk_chunks"] == 4
    assert summary["total_estimated_tokens"] == 310
    assert summary["token_spread"] == 50
    assert summary["token_imbalance_ratio"] == pytest.approx(50 / (310 / 3))


def test_empty_database_still_returns_exactly_three_batches(tmp_path):
    database = tmp_path / "empty.db"
    init_db(database)
    with get_connection(database) as connection:
        plan = build_batch_plan(connection)

    assert len(plan["batches"]) == 3
    assert all(batch["items"] == [] for batch in plan["batches"])
    assert plan["summary"]["total_high_risk_candidates"] == 0
    assert plan["summary"]["token_spread"] == 0
    assert plan["summary"]["token_imbalance_ratio"] == 0


def test_batches_cli_isolates_db_writes_json_and_preserves_rows(tmp_path, capsys):
    selected = tmp_path / "selected.db"
    untouched = tmp_path / "untouched.db"
    output = tmp_path / "output" / "batches.json"
    _seed_batch_database(selected)
    init_db(untouched)
    tables = ("files", "symbols", "chunks", "signals", "candidates")
    with get_connection(selected) as connection:
        before = tuple(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables)

    assert main(["--db", str(selected), "batches", "--min-score", "7", "--json", str(output)]) == 0
    stdout = capsys.readouterr().out
    payload = json.loads(output.read_text(encoding="utf-8"))

    assert "[BATCH 3]" in stdout
    assert set(payload) == {"summary", "batches", "items"}
    assert payload["summary"]["total_high_risk_candidates"] == 5
    assert "source" not in json.dumps(payload)
    with get_connection(selected) as connection:
        after = tuple(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables)
    with get_connection(untouched) as connection:
        assert connection.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
    assert after == before
