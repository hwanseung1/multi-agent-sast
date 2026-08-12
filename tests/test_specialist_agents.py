import hashlib
import json
from pathlib import Path

import pytest

from pipeline import main
from src.agents import DataflowAgent, IntegerLogicAgent, MemoryAgent, run_agent_plan
from src.agents.result import AgentResultValidationError, validate_agent_result
from src.backends import MockBackend
from src.db import get_connection, init_db


def _seed(database: Path, root: Path) -> None:
    root.mkdir()
    source_path = root / "agents.c"
    sources = [
        "void mem(void) { copy(); }",
        "void flow(void) { sink(); }",
        "void integer(void) { size_t n = count * 4; }",
    ]
    source_path.write_text("\n".join(sources) + "\n", encoding="utf-8")
    init_db(database)
    with get_connection(database) as connection:
        connection.execute("INSERT INTO files VALUES(1,?,?,?,?)", (str(source_path.resolve()), "C", source_path.stat().st_size, "filehash"))
        for index, (name, source, category) in enumerate(zip(("mem", "flow", "integer"), sources, ("memory", "dataflow", "integer_logic")), 1):
            connection.execute("INSERT INTO symbols VALUES(?,?,?,?,?,?,?)", (index, 1, name, "function", None, index, index))
            connection.execute("INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?)", (index, 1, index, "function_definition", index, index, hashlib.sha256(source.encode()).hexdigest(), 10))
            connection.execute("INSERT INTO candidates(id,chunk_id,category,risk_score) VALUES(?,?,?,7)", (100 + index, index, category))
            connection.execute("INSERT INTO signals(id,chunk_id,file_id,tool,rule_id,category,line,severity,message) VALUES(?,?,1,'rg','rule',?,?,'WARNING','signal')", (index, index, category, index))


def _context(source="void mem(void) { copy(); }"):
    return {"chunk_id": 1, "file": "/target/agents.c", "symbol": "mem", "start_line": 1,
            "end_line": 1, "code_hash": "abc", "signals": [], "source": source,
            "source_token_estimate": 10}


def _job(agent_type="memory"):
    return {"job_id": "job-1", "candidate_id": 101, "chunk_id": 1, "agent_type": agent_type,
            "category": agent_type, "risk_score": 7.0, "batch_id": 1, "context_ref": 1}


def test_skills_prompts_load_and_specialists_are_separate():
    agents = [MemoryAgent(MockBackend()), DataflowAgent(MockBackend()), IntegerLogicAgent(MockBackend())]
    assert [agent.agent_type for agent in agents] == ["memory", "dataflow", "integer_logic"]
    assert all(agent.load_skill().strip() for agent in agents)
    prompts = [agent.load_prompts()[1] for agent in agents]
    assert len(set(prompts)) == 3


def test_prompt_contains_only_its_source_exactly_once():
    source = "UNIQUE_CURRENT_SOURCE();"
    prompt = MemoryAgent(MockBackend()).build_prompt(_job(), _context(source))
    assert prompt.count(source) == 1
    assert "OTHER_CHUNK_SOURCE" not in prompt


def test_agents_reject_wrong_job_and_mock_is_deterministic():
    backend = MockBackend()
    agent = MemoryAgent(backend)
    first, _ = agent.run(_job(), _context())
    second, _ = agent.run(_job(), _context())
    assert first == second
    assert first["backend"] == "mock" and first["is_mock"] is True
    with pytest.raises(ValueError):
        agent.run(_job("dataflow"), _context())


def test_agent_result_schema_validation():
    valid = MockBackend().run("prompt", {**_context(), **_job()})
    assert validate_agent_result(valid)["verdict"] == "need_context"
    for key, value, match in [
        ("verdict", "maybe", "verdict"), ("confidence", 1.1, "confidence"),
        ("agent_type", "other", "agent_type"), ("evidence", [{"line": 0, "reason": "x"}], "evidence line"),
        ("needs_context", [{"type": "repository"}], "context request"),
    ]:
        invalid = {**valid, key: value}
        with pytest.raises(AgentResultValidationError, match=match):
            validate_agent_result(invalid)
    missing = dict(valid)
    del missing["cwe"]
    with pytest.raises(AgentResultValidationError, match="missing required"):
        validate_agent_result(missing)


def test_three_batches_persist_idempotently_without_findings(tmp_path):
    database, root = tmp_path / "agents.db", tmp_path / "target"
    _seed(database, root)
    with get_connection(database) as connection:
        report = run_agent_plan(connection, root, MockBackend(), 7)
        assert report["summary"]["batches"] == 3
        assert report["summary"]["jobs"] == 3
        assert report["summary"]["agent_jobs"] == {"memory": 1, "dataflow": 1, "integer_logic": 1}
        assert connection.execute("SELECT COUNT(*) FROM agent_runs").fetchone()[0] == 3
        assert connection.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 0
        run_agent_plan(connection, root, MockBackend(), 7)
        assert connection.execute("SELECT COUNT(*) FROM agent_runs").fetchone()[0] == 3
        assert set(connection.execute("SELECT input_tokens FROM agent_runs").fetchone()) == {0}


def test_single_batch_and_cli_json_are_source_free(tmp_path):
    database, root = tmp_path / "agents.db", tmp_path / "target"
    output = tmp_path / "report.json"
    _seed(database, root)
    assert main(["--db", str(database), "agent-run", "--target-root", str(root), "--backend", "mock", "--batch", "1", "--json", str(output)]) == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["summary"]["batches"] == 1
    assert "void mem" not in output.read_text(encoding="utf-8")
