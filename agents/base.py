"""Base agent: structured run() wrapper, LLM JSON helper, and error mapping."""
from __future__ import annotations

import time
from pathlib import Path

from providers.base import LLMProvider, LLMRequest
from schemas.errors import MalformedOutputError, PipelineError
from schemas.models import AgentResult, TaskSpec
from schemas.validation import parse_llm_json, validate_against

SYSTEM_PROMPT = (
    "You produce operational Standard Operating Procedure content for a mental wellness crisis "
    "response process. All content is guidance requiring qualified human review. Never give "
    "diagnoses or treatment instructions. Never invent sources, legal provisions or "
    "jurisdiction-specific obligations; use clearly marked placeholders for anything unknown. "
    "Require a human decision for every high-risk or uncertain situation. "
    "Reply with a single JSON object and nothing else."
)


class BaseAgent:
    agent_id = "base"
    role = ""
    responsibilities: list = []
    output_schema: dict = {}

    def __init__(self, provider: LLMProvider, output_dir: Path, config: dict):
        self.provider = provider
        self.output_dir = Path(output_dir)
        self.config = config

    # ---- to be implemented by subclasses -------------------------------------------------
    def execute(self, task: TaskSpec, deps: dict):
        """Return (structured_output, evidence, validation_results)."""
        raise NotImplementedError

    # ---- shared --------------------------------------------------------------------------
    def ask_json(self, tag: str, prompt: str, schema: dict, context: dict | None = None) -> dict:
        resp = self.provider.complete(LLMRequest(SYSTEM_PROMPT, prompt, tag, context or {}))
        data = parse_llm_json(resp.text)
        errs = validate_against(data, schema)
        if errs:
            raise MalformedOutputError(f"LLM output for '{tag}' failed schema validation: {errs}")
        return data

    def run(self, task: TaskSpec) -> AgentResult:
        t0 = time.perf_counter()
        meta = {"agent_id": self.agent_id, "provider": self.provider.name, "model": self.provider.model}
        deps = task.input_context.get("dependency_outputs", {})
        try:
            out, evidence, validation = self.execute(task, deps)
            meta.update(duration_s=round(time.perf_counter() - t0, 4), retryable=False)
            return AgentResult(task.task_id, "success", out, evidence, validation, [], meta)
        except PipelineError as e:
            meta.update(duration_s=round(time.perf_counter() - t0, 4), retryable=e.retryable,
                        error_type=type(e).__name__)
            return AgentResult(task.task_id, "error", {}, [], {}, [f"{type(e).__name__}: {e}"], meta)
        except Exception as e:  # unexpected bug: do not retry blindly
            meta.update(duration_s=round(time.perf_counter() - t0, 4), retryable=False,
                        error_type=type(e).__name__)
            return AgentResult(task.task_id, "error", {}, [], {}, [f"UnexpectedError {type(e).__name__}: {e}"], meta)
