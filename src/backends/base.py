"""Backend abstraction for specialist agents."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Mapping


class LLMBackend(ABC):
    """A backend receives only an assembled prompt and minimal job context."""

    name: str

    @abstractmethod
    def run(self, prompt: str, context: Mapping[str, Any]) -> Mapping[str, Any]:
        """Return a structured result payload without performing validation."""
