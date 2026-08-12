"""Read-only calculations for repository and token-reduction metrics."""

from __future__ import annotations

from sqlite3 import Connection
from typing import Any

from src.candidate.ranker import HIGH_RISK_THRESHOLD

CATEGORIES = ("memory", "dataflow", "integer_logic")


def _count(connection: Connection, query: str, parameters: tuple = ()) -> int:
    return int(connection.execute(query, parameters).fetchone()[0])


def _reduction(selected: int, total: int) -> float:
    """Return 1 - selected / total; an empty baseline has reduction 0."""
    return 1.0 - (selected / total) if total else 0.0


def collect_repository_metrics(
    connection: Connection, min_score: float = HIGH_RISK_THRESHOLD
) -> dict[str, Any]:
    """Calculate metrics without changing database state.

    Candidate token totals select distinct chunk IDs before summing, because one
    chunk can produce candidates in more than one category.
    """
    files = _count(connection, "SELECT COUNT(*) FROM files")
    symbols = _count(connection, "SELECT COUNT(*) FROM symbols")
    function_chunks = _count(connection, "SELECT COUNT(*) FROM chunks")
    total_tokens = _count(connection, "SELECT COALESCE(SUM(token_estimate), 0) FROM chunks")
    signals = _count(connection, "SELECT COUNT(*) FROM signals")
    candidates = _count(connection, "SELECT COUNT(*) FROM candidates")
    unique_candidate_chunks = _count(
        connection, "SELECT COUNT(DISTINCT chunk_id) FROM candidates"
    )
    high_risk_candidates = _count(
        connection, "SELECT COUNT(*) FROM candidates WHERE risk_score >= ?", (min_score,)
    )
    unique_high_risk_chunks = _count(
        connection,
        "SELECT COUNT(DISTINCT chunk_id) FROM candidates WHERE risk_score >= ?",
        (min_score,),
    )
    candidate_tokens = _count(
        connection,
        """SELECT COALESCE(SUM(ch.token_estimate), 0)
           FROM chunks ch
           JOIN (SELECT DISTINCT chunk_id FROM candidates) selected
             ON selected.chunk_id = ch.id""",
    )
    high_risk_tokens = _count(
        connection,
        """SELECT COALESCE(SUM(ch.token_estimate), 0)
           FROM chunks ch
           JOIN (SELECT DISTINCT chunk_id FROM candidates WHERE risk_score >= ?) selected
             ON selected.chunk_id = ch.id""",
        (min_score,),
    )

    category_metrics: dict[str, dict[str, int]] = {}
    for category in CATEGORIES:
        category_metrics[category] = {
            "candidate_count": _count(
                connection,
                "SELECT COUNT(*) FROM candidates WHERE category = ?",
                (category,),
            ),
            "high_risk_count": _count(
                connection,
                "SELECT COUNT(*) FROM candidates WHERE category = ? AND risk_score >= ?",
                (category, min_score),
            ),
        }

    return {
        "min_score": min_score,
        "repository": {
            "files": files,
            "symbols": symbols,
            "function_chunks": function_chunks,
        },
        "token_estimate": {"total_chunk_estimated_tokens": total_tokens},
        "static_analysis": {
            "signals": signals,
            "candidates": candidates,
            "unique_candidate_chunks": unique_candidate_chunks,
            "high_risk_candidates": high_risk_candidates,
            "unique_high_risk_chunks": unique_high_risk_chunks,
        },
        "candidate_category": category_metrics,
        "reduction": {
            "candidate_chunk_reduction_ratio": _reduction(
                unique_candidate_chunks, function_chunks
            ),
            "high_risk_chunk_reduction_ratio": _reduction(
                unique_high_risk_chunks, function_chunks
            ),
            "candidate_token_estimate": candidate_tokens,
            "high_risk_token_estimate": high_risk_tokens,
            "candidate_token_reduction_ratio": _reduction(
                candidate_tokens, total_tokens
            ),
            "high_risk_token_reduction_ratio": _reduction(
                high_risk_tokens, total_tokens
            ),
        },
    }

