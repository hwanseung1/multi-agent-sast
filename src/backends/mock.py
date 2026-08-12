"""Deterministic, zero-cost backend used for orchestration tests."""

from __future__ import annotations

from typing import Any, Mapping

from .base import LLMBackend


class MockBackend(LLMBackend):
    """Return clearly marked synthetic results; no external process is called."""

    name = "mock"

    def run(self, prompt: str, context: Mapping[str, Any]) -> Mapping[str, Any]:
        agent_type = str(context["agent_type"])
        classes = {
            "memory": ("mock_memory_review", "CWE-119"),
            "dataflow": ("mock_dataflow_review", "CWE-78"),
            "integer_logic": ("mock_integer_logic_review", "CWE-190"),
        }
        vulnerability_class, cwe = classes[agent_type]
        signals = context.get("signals", [])
        line = next(
            (signal.get("line") for signal in signals if signal.get("line") is not None),
            context.get("start_line"),
        )
        return {
            "job_id": context["job_id"],
            "candidate_id": context["candidate_id"],
            "chunk_id": context["chunk_id"],
            "agent_type": agent_type,
            "verdict": "need_context",
            "vulnerability_class": vulnerability_class,
            "cwe": cwe,
            "confidence": 0.0,
            "evidence": [{"line": int(line), "reason": "Mock backend synthetic evidence"}],
            "needs_context": [{"type": "caller", "symbol": str(context["symbol"])}],
            "backend": "mock",
            "is_mock": True,
        }
