"""Create deterministic, source-free specialist agent execution plans."""

from __future__ import annotations

from pathlib import Path
from sqlite3 import Connection
from typing import Any

from src.batching import build_batch_plan
from src.candidate.ranker import HIGH_RISK_THRESHOLD
from src.context import build_context, context_metadata

AGENT_TYPE_BY_CATEGORY = {
    "memory": "memory",
    "dataflow": "dataflow",
    "integer_logic": "integer_logic",
}


def route_category(category: str) -> str | None:
    """Return the explicit specialist mapping, or None for an unknown category."""
    return AGENT_TYPE_BY_CATEGORY.get(category)


def build_agent_plan(
    connection: Connection,
    target_root: str | Path,
    min_score: float = HIGH_RISK_THRESHOLD,
) -> dict[str, Any]:
    """Combine the existing three-batch plan with shared contexts and jobs."""
    batch_plan = build_batch_plan(connection, min_score)
    chunk_batches = {
        int(item["chunk_id"]): int(batch["batch_id"])
        for batch in batch_plan["batches"]
        for item in batch["items"]
    }
    contexts: dict[str, dict[str, Any]] = {}
    jobs: list[dict[str, Any]] = []
    unrouted: list[dict[str, Any]] = []

    for item in batch_plan["items"]:
        chunk_id = int(item["chunk_id"])
        packet = build_context(
            connection, target_root, chunk_id, candidate_ids=item["candidate_ids"]
        )
        contexts[str(chunk_id)] = context_metadata(packet)
        placeholders = ",".join("?" for _ in item["candidate_ids"])
        candidates = connection.execute(
            f"""SELECT id, category, risk_score FROM candidates
                 WHERE chunk_id=? AND id IN ({placeholders}) ORDER BY id""",
            (chunk_id, *item["candidate_ids"]),
        ).fetchall()
        for candidate in candidates:
            category = candidate["category"]
            agent_type = route_category(category)
            base = {
                "candidate_id": int(candidate["id"]),
                "chunk_id": chunk_id,
                "category": category,
                "risk_score": float(candidate["risk_score"]),
                "batch_id": chunk_batches[chunk_id],
                "context_ref": chunk_id,
            }
            if agent_type is None:
                unrouted.append({**base, "reason": "unknown category"})
            else:
                jobs.append(
                    {
                        "job_id": f"batch-{base['batch_id']}-candidate-{base['candidate_id']}",
                        "agent_type": agent_type,
                        **base,
                    }
                )

    category_counts = {
        category: sum(job["category"] == category for job in jobs)
        for category in AGENT_TYPE_BY_CATEGORY
    }
    return {
        "summary": {
            "batches": len(batch_plan["batches"]),
            "contexts": len(contexts),
            "jobs": len(jobs),
            "unrouted": len(unrouted),
            "category_jobs": category_counts,
            "min_score": min_score,
        },
        "batches": batch_plan["batches"],
        "contexts": contexts,
        "jobs": jobs,
        "unrouted": unrouted,
    }
