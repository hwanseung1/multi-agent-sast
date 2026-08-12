import hashlib
import json
from pathlib import Path

import pytest

from pipeline import main
from src.context import ContextBuildError, StaleSourceError, build_context, context_metadata
from src.db import get_connection, init_db
from src.routing import build_agent_plan, route_category


def _seed(database: Path, root: Path, *, unknown: bool = False) -> Path:
    root.mkdir()
    source_path = root / "sample.c"
    source = "header\nint one(void) {\n    return 1;\n}\n\nint two(void) { return 2; }\n"
    source_path.write_text(source, encoding="utf-8")
    first = "int one(void) {\n    return 1;\n}"
    second = "int two(void) { return 2; }"
    init_db(database)
    with get_connection(database) as connection:
        connection.execute("INSERT INTO files VALUES(1,?,?,?,?)", (str(source_path.resolve()), "C", len(source), "filehash"))
        connection.executemany(
            "INSERT INTO symbols VALUES(?,?,?,?,?,?,?)",
            [(1, 1, "one", "function", None, 2, 4), (2, 1, "two", "function", None, 6, 6)],
        )
        connection.executemany(
            "INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?)",
            [
                (10, 1, 1, "function_definition", 2, 4, hashlib.sha256(first.encode()).hexdigest(), 12),
                (20, 1, 2, "function_definition", 6, 6, hashlib.sha256(second.encode()).hexdigest(), 9),
            ],
        )
        connection.executemany(
            "INSERT INTO candidates(id,chunk_id,category,risk_score) VALUES(?,?,?,?)",
            [(101, 10, "memory", 9), (102, 10, "integer_logic", 8), (201, 20, "dataflow", 7)],
        )
        if unknown:
            connection.execute(
                "INSERT INTO candidates(id,chunk_id,category,risk_score) VALUES(301,20,'mystery',8)"
            )
        connection.execute(
            """INSERT INTO signals(id,chunk_id,file_id,tool,rule_id,category,line,severity,message)
               VALUES(1,10,1,'semgrep','c-copy','memory',3,'WARNING','copy signal')"""
        )
        connection.commit()
    return source_path


def test_exact_inclusive_source_hash_signals_and_candidate_metadata(tmp_path):
    database = tmp_path / "context.db"
    root = tmp_path / "target"
    _seed(database, root)
    with get_connection(database) as connection:
        packet = build_context(connection, root, 10)

    assert packet["source"] == "int one(void) {\n    return 1;\n}"
    assert packet["start_line"] == 2 and packet["end_line"] == 4
    assert packet["candidate_ids"] == [101, 102]
    assert packet["categories"] == ["memory", "integer_logic"]
    assert packet["max_risk_score"] == 9
    assert packet["stale"] is False
    assert packet["signals"] == [{
        "tool": "semgrep", "rule_id": "c-copy", "category": "memory",
        "line": 3, "severity": "WARNING", "message": "copy signal",
    }]
    assert "source" not in context_metadata(packet)


def test_stale_source_is_rejected(tmp_path):
    database = tmp_path / "context.db"
    root = tmp_path / "target"
    source_path = _seed(database, root)
    source_path.write_text(source_path.read_text().replace("return 1", "return 0"), encoding="utf-8")
    with get_connection(database) as connection, pytest.raises(
        StaleSourceError, match="source changed after indexing; re-index required"
    ):
        build_context(connection, root, 10)


def test_target_root_allows_inside_and_rejects_outside_and_symlink(tmp_path):
    database = tmp_path / "context.db"
    root = tmp_path / "target"
    _seed(database, root)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    with get_connection(database) as connection:
        assert build_context(connection, root, 10)["chunk_id"] == 10
        with pytest.raises(ContextBuildError, match="outside target root"):
            build_context(connection, elsewhere, 10)

    outside = tmp_path / "outside.c"
    outside.write_text("int x(void){}", encoding="utf-8")
    link = root / "escape.c"
    link.symlink_to(outside)
    with get_connection(database) as connection:
        connection.execute("UPDATE files SET path=? WHERE id=1", (str(link),))
        connection.commit()
        with pytest.raises(ContextBuildError, match="outside target root"):
            build_context(connection, root, 10)


def test_deterministic_routing_shared_context_batches_and_unrouted(tmp_path):
    database = tmp_path / "plan.db"
    root = tmp_path / "target"
    _seed(database, root, unknown=True)
    assert route_category("memory") == "memory"
    assert route_category("dataflow") == "dataflow"
    assert route_category("integer_logic") == "integer_logic"
    assert route_category("mystery") is None

    with get_connection(database) as connection:
        plan = build_agent_plan(connection, root, 7)
    assert plan["summary"] == {
        "batches": 3, "contexts": 2, "jobs": 3, "unrouted": 1,
        "category_jobs": {"memory": 1, "dataflow": 1, "integer_logic": 1},
        "min_score": 7,
    }
    assert set(plan["contexts"]) == {"10", "20"}
    assert all("source" not in value for value in plan["contexts"].values())
    chunk_batch = {
        item["chunk_id"]: batch["batch_id"]
        for batch in plan["batches"] for item in batch["items"]
    }
    assert len(plan["batches"]) == 3
    assert all(job["batch_id"] == chunk_batch[job["chunk_id"]] for job in plan["jobs"])
    assert all(job["context_ref"] == job["chunk_id"] and "source" not in job for job in plan["jobs"])
    assert plan["unrouted"][0]["category"] == "mystery"


def test_context_and_agent_plan_cli_are_read_only_and_json_has_no_source(tmp_path, capsys):
    database = tmp_path / "plan.db"
    root = tmp_path / "target"
    output = tmp_path / "output" / "agent-plan.json"
    _seed(database, root)
    before_hash = hashlib.sha256(database.read_bytes()).hexdigest()

    assert main(["--db", str(database), "context", "--target-root", str(root), "--chunk-id", "10"]) == 0
    context_output = capsys.readouterr().out
    assert "hash_validation: valid (stale=false)" in context_output
    assert "int one(void)" not in context_output
    assert main(["--db", str(database), "agent-plan", "--target-root", str(root), "--min-score", "7", "--json", str(output)]) == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert '"source"' not in output.read_text(encoding="utf-8")
    assert payload["summary"]["contexts"] == 2
    assert hashlib.sha256(database.read_bytes()).hexdigest() == before_hash
