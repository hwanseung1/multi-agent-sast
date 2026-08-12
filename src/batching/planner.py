"""Build deterministic batches from unique high-risk function chunks."""

from __future__ import annotations

from sqlite3 import Connection
from typing import Any

from src.candidate.ranker import HIGH_RISK_THRESHOLD
from src.metrics.repository_metrics import CATEGORIES

BATCH_COUNT = 3


def build_batch_plan(
    connection: Connection,
    min_score: float = HIGH_RISK_THRESHOLD,
    batch_count: int = BATCH_COUNT,
) -> dict[str, Any]:
    """Return a read-only batch plan grouped by unique chunk.

    Items are ordered by risk and size before greedy placement in the batch
    with the smallest current token total. Batch ID resolves every tie.
    """
    if batch_count <= 0:
        raise ValueError("batch_count must be greater than zero")

    rows = connection.execute(
        """SELECT c.id candidate_id, c.category, c.risk_score,
                  ch.id chunk_id, ch.token_estimate, f.path file,
                  COALESCE(s.name, '<unknown>') symbol,
                  ch.start_line, ch.end_line
           FROM candidates c
           JOIN chunks ch ON ch.id = c.chunk_id
           JOIN files f ON f.id = ch.file_id
           LEFT JOIN symbols s ON s.id = ch.symbol_id
           WHERE c.risk_score >= ?
           ORDER BY ch.id ASC, c.id ASC""",
        (min_score,),
    ).fetchall()

    grouped: dict[int, dict[str, Any]] = {}
    for row in rows:
        chunk_id = int(row["chunk_id"])
        item = grouped.setdefault(
            chunk_id,
            {
                "chunk_id": chunk_id,
                "candidate_ids": [],
                "categories": [],
                "max_risk_score": float(row["risk_score"]),
                "token_estimate": int(row["token_estimate"]),
                "file": row["file"],
                "symbol": row["symbol"],
                "start_line": int(row["start_line"]),
                "end_line": int(row["end_line"]),
            },
        )
        item["candidate_ids"].append(int(row["candidate_id"]))
        if row["category"] not in item["categories"]:
            item["categories"].append(row["category"])
        item["max_risk_score"] = max(
            item["max_risk_score"], float(row["risk_score"])
        )

    items = sorted(
        grouped.values(),
        key=lambda item: (
            -item["max_risk_score"],
            -item["token_estimate"],
            item["chunk_id"],
        ),
    )
    batches = [
        {"batch_id": batch_id, "estimated_tokens": 0, "items": []}
        for batch_id in range(1, batch_count + 1)
    ]
    for item in items:
        batch = min(batches, key=lambda value: (value["estimated_tokens"], value["batch_id"]))
        batch["items"].append(item)
        batch["estimated_tokens"] += item["token_estimate"]

    for batch in batches:
        batch_items = batch["items"]
        category_counts = {
            category: sum(item["categories"].count(category) for item in batch_items)
            for category in CATEGORIES
        }
        risk_scores = [item["max_risk_score"] for item in batch_items]
        batch.update(
            {
                "unique_chunks": len(batch_items),
                "candidate_count": sum(len(item["candidate_ids"]) for item in batch_items),
                "category_counts": category_counts,
                "max_risk_score": max(risk_scores, default=0.0),
                "average_risk_score": sum(risk_scores) / len(risk_scores) if risk_scores else 0.0,
            }
        )

    token_totals = [batch["estimated_tokens"] for batch in batches]
    min_tokens = min(token_totals)
    max_tokens = max(token_totals)
    average_tokens = sum(token_totals) / batch_count
    spread = max_tokens - min_tokens
    summary = {
        "min_score": min_score,
        "batch_count": batch_count,
        "total_high_risk_candidates": len(rows),
        "total_unique_high_risk_chunks": len(items),
        "total_estimated_tokens": sum(token_totals),
        "batch_estimated_tokens": token_totals,
        "min_batch_tokens": min_tokens,
        "max_batch_tokens": max_tokens,
        "token_spread": spread,
        "token_imbalance_ratio": spread / average_tokens if average_tokens else 0.0,
    }
    return {"summary": summary, "batches": batches, "items": items}
