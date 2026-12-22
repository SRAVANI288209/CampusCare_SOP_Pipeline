"""Provider abstraction. Agents only ever see LLMProvider.complete()."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class LLMRequest:
    system: str
    prompt: str
    tag: str  # logical task name (used for logging; the mock provider dispatches on it)
    context: dict = field(default_factory=dict)  # structured hints; NEVER sent to external providers


@dataclass
class LLMResponse:
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0


class LLMProvider(ABC):
    name = "base"
    model = "n/a"
    external = False  # True => data leaves the machine => privacy guard applies
    price_per_1k_prompt = 0.0
    price_per_1k_completion = 0.0

    @abstractmethod
    def complete(self, request: LLMRequest) -> LLMResponse: ...

    def estimate_cost(self, resp: LLMResponse) -> float:
        return (resp.prompt_tokens / 1000.0) * self.price_per_1k_prompt + \
               (resp.completion_tokens / 1000.0) * self.price_per_1k_completion


def approx_tokens(text: str) -> int:
    return max(1, len(text) // 4)
