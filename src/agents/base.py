"""Common specialist agent prompt assembly and execution."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from src.backends import LLMBackend
from .result import AgentResultValidationError, validate_agent_result

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
PROMPT_ROOT = PROJECT_ROOT / "prompts"
SKILL_ROOT = PROJECT_ROOT / "skills"
PROMPT_VERSION = "specialist-v1"


class SpecialistAgent:
    agent_type: str

    def __init__(self, backend: LLMBackend) -> None:
        self.backend = backend

    def load_skill(self) -> str:
        return (SKILL_ROOT / f"{self.agent_type}.md").read_text(encoding="utf-8")

    def load_prompts(self) -> tuple[str, str]:
        return (
            (PROMPT_ROOT / "common.txt").read_text(encoding="utf-8"),
            (PROMPT_ROOT / f"{self.agent_type}.txt").read_text(encoding="utf-8"),
        )

    def build_prompt(self, job: Mapping[str, Any], context: Mapping[str, Any]) -> str:
        common, specialist = self.load_prompts()
        metadata = {
            key: context[key]
            for key in ("chunk_id", "file", "symbol", "start_line", "end_line", "code_hash")
        }
        candidate = {key: job[key] for key in ("job_id", "candidate_id", "category", "risk_score")}
        return "\n\n".join([
            common.strip(), specialist.strip(),
            "[CANDIDATE_METADATA]\n" + json.dumps({**candidate, **metadata}, ensure_ascii=False, sort_keys=True),
            "[STATIC_SIGNALS]\n" + json.dumps(context["signals"], ensure_ascii=False, sort_keys=True),
            "[FUNCTION_SOURCE]\n" + str(context["source"]),
        ])

    def run(self, job: Mapping[str, Any], context: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
        if job["agent_type"] != self.agent_type:
            raise ValueError(f"job for {job['agent_type']} cannot run on {self.agent_type}")
        prompt = self.build_prompt(job, context)
        backend_context = {**context, **job, "agent_type": self.agent_type}
        result = validate_agent_result(self.backend.run(prompt, backend_context))
        for key in ("job_id", "candidate_id", "chunk_id", "agent_type"):
            if result[key] != backend_context[key]:
                raise AgentResultValidationError(f"backend result {key} does not match job")
        return result, prompt
