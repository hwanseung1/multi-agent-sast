"""Internal validation for structured specialist results."""

from __future__ import annotations

from typing import Any, Mapping

VERDICTS = frozenset({"likely", "unlikely", "need_context"})
AGENT_TYPES = frozenset({"memory", "dataflow", "integer_logic"})
CONTEXT_REQUEST_TYPES = frozenset({"caller", "callee", "type", "macro", "lines"})
REQUIRED_KEYS = frozenset({
    "job_id", "candidate_id", "chunk_id", "agent_type", "verdict",
    "vulnerability_class", "cwe", "confidence", "evidence", "needs_context",
})


class AgentResultValidationError(ValueError):
    """Raised when a backend response is not a valid Agent Result."""


def validate_agent_result(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and copy a backend payload using only the Python standard library."""
    if not isinstance(payload, Mapping):
        raise AgentResultValidationError("result must be an object")
    missing = REQUIRED_KEYS - payload.keys()
    if missing:
        raise AgentResultValidationError(f"missing required keys: {', '.join(sorted(missing))}")
    if payload["agent_type"] not in AGENT_TYPES:
        raise AgentResultValidationError("invalid agent_type")
    if payload["verdict"] not in VERDICTS:
        raise AgentResultValidationError("invalid verdict")
    confidence = payload["confidence"]
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0.0 <= confidence <= 1.0:
        raise AgentResultValidationError("confidence must be between 0.0 and 1.0")
    for key in ("job_id", "vulnerability_class", "cwe"):
        if not isinstance(payload[key], str):
            raise AgentResultValidationError(f"{key} must be a string")
    for key in ("candidate_id", "chunk_id"):
        if isinstance(payload[key], bool) or not isinstance(payload[key], int):
            raise AgentResultValidationError(f"{key} must be an integer")
    evidence = payload["evidence"]
    if not isinstance(evidence, list):
        raise AgentResultValidationError("evidence must be a list")
    for item in evidence:
        if not isinstance(item, Mapping) or set(item) != {"line", "reason"}:
            raise AgentResultValidationError("each evidence item requires line and reason")
        if isinstance(item["line"], bool) or not isinstance(item["line"], int) or item["line"] <= 0:
            raise AgentResultValidationError("evidence line must be a positive integer")
        if not isinstance(item["reason"], str) or not item["reason"].strip():
            raise AgentResultValidationError("evidence reason must be a non-empty string")
    requests = payload["needs_context"]
    if not isinstance(requests, list):
        raise AgentResultValidationError("needs_context must be a list")
    for item in requests:
        if not isinstance(item, Mapping) or item.get("type") not in CONTEXT_REQUEST_TYPES:
            raise AgentResultValidationError("invalid context request type")
        allowed = {"type", "symbol", "start_line", "end_line"}
        if not set(item).issubset(allowed):
            raise AgentResultValidationError("unknown context request key")
        if item["type"] in {"caller", "callee", "type", "macro"} and not isinstance(item.get("symbol"), str):
            raise AgentResultValidationError("symbol context request requires symbol")
        if item["type"] == "lines":
            start, end = item.get("start_line"), item.get("end_line")
            if not isinstance(start, int) or not isinstance(end, int) or start <= 0 or end < start:
                raise AgentResultValidationError("lines request requires a valid range")
    return dict(payload)
