"""Execute deterministic agent plans and persist validated results."""

from __future__ import annotations

import json
from pathlib import Path
from sqlite3 import Connection
from typing import Any

from src.backends import LLMBackend
from src.context import build_context
from src.routing import build_agent_plan
from .base import PROMPT_VERSION
from .dataflow import DataflowAgent
from .integer_logic import IntegerLogicAgent
from .memory import MemoryAgent


def _store_result(
    connection: Connection, job: dict[str, Any], context: dict[str, Any],
    backend: LLMBackend, result: dict[str, Any],
) -> int:
    """Update an identical execution key, otherwise insert one run."""
    result_json = json.dumps(
        {
            **result,
            "metadata": {
                "backend": backend.name,
                "is_mock": backend.name == "mock",
                "source_code_hash": context["code_hash"],
                "estimated_input_tokens": context["source_token_estimate"],
            },
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    existing_id = None
    rows = connection.execute(
        """SELECT id, result_json FROM agent_runs
           WHERE candidate_id=? AND agent_type=? AND prompt_version=? ORDER BY id""",
        (job["candidate_id"], job["agent_type"], PROMPT_VERSION),
    ).fetchall()
    for row in rows:
        try:
            metadata = json.loads(row["result_json"] or "{}").get("metadata", {})
        except (json.JSONDecodeError, AttributeError):
            continue
        if metadata.get("backend") == backend.name and metadata.get("source_code_hash") == context["code_hash"]:
            existing_id = int(row["id"])
            break
    values = (result["verdict"], result["confidence"], 0, 0, result_json)
    if existing_id is None:
        cursor = connection.execute(
            """INSERT INTO agent_runs
               (candidate_id,agent_type,verdict,confidence,input_tokens,output_tokens,prompt_version,result_json)
               VALUES(?,?,?,?,?,?,?,?)""",
            (job["candidate_id"], job["agent_type"], *values[:4], PROMPT_VERSION, values[4]),
        )
        return int(cursor.lastrowid)
    connection.execute(
        """UPDATE agent_runs SET verdict=?,confidence=?,input_tokens=?,output_tokens=?,
           result_json=?,created_at=CURRENT_TIMESTAMP WHERE id=?""",
        (*values, existing_id),
    )
    return existing_id


def run_agent_plan(
    connection: Connection, target_root: str | Path, backend: LLMBackend,
    min_score: float = 7, batch_id: int | None = None,
) -> dict[str, Any]:
    """Run all selected jobs with minimal contexts and persist only valid results."""
    if batch_id is not None and batch_id not in {1, 2, 3}:
        raise ValueError("batch must be 1, 2, or 3")
    plan = build_agent_plan(connection, target_root, min_score)
    agents = {
        "memory": MemoryAgent(backend),
        "dataflow": DataflowAgent(backend),
        "integer_logic": IntegerLogicAgent(backend),
    }
    selected = [job for job in plan["jobs"] if batch_id is None or job["batch_id"] == batch_id]
    contexts: dict[int, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    for job in selected:
        chunk_id = int(job["chunk_id"])
        if chunk_id not in contexts:
            candidate_ids = [item["candidate_id"] for item in selected if item["chunk_id"] == chunk_id]
            contexts[chunk_id] = build_context(connection, target_root, chunk_id, candidate_ids)
        result, _prompt = agents[job["agent_type"]].run(job, contexts[chunk_id])
        run_id = _store_result(connection, job, contexts[chunk_id], backend, result)
        results.append({**result, "agent_run_id": run_id})
    connection.commit()

    batch_ids = sorted({job["batch_id"] for job in selected})
    batch_results = []
    for current in batch_ids:
        jobs = [job for job in selected if job["batch_id"] == current]
        batch_results.append({
            "batch_id": current,
            "jobs": len(jobs),
            "agent_jobs": {kind: sum(job["agent_type"] == kind for job in jobs) for kind in agents},
        })
    verdicts = {name: sum(result["verdict"] == name for result in results) for name in ("likely", "unlikely", "need_context")}
    summary = {
        "backend": backend.name,
        "batches": len(batch_ids),
        "contexts": len(contexts),
        "jobs": len(selected),
        "agent_jobs": {kind: sum(job["agent_type"] == kind for job in selected) for kind in agents},
        "verdicts": verdicts,
        "mock_results": sum(result.get("is_mock") is True for result in results),
        "input_tokens": 0,
        "output_tokens": 0,
        "estimated_input_tokens": sum(context["source_token_estimate"] for context in contexts.values()),
    }
    return {"summary": summary, "batch_results": batch_results, "agent_results": results}
