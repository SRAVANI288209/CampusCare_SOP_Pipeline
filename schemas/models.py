"""Core data contracts (stdlib dataclasses; same shape as the spec's section 7)."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any


class TaskState(str, Enum):
    PENDING = "PENDING"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    REVIEW = "REVIEW"
    APPROVED = "APPROVED"
    FAILED = "FAILED"


ALLOWED_TRANSITIONS = {
    TaskState.PENDING: {TaskState.ASSIGNED},
    TaskState.ASSIGNED: {TaskState.IN_PROGRESS},
    TaskState.IN_PROGRESS: {TaskState.REVIEW, TaskState.ASSIGNED, TaskState.FAILED},
    TaskState.REVIEW: {TaskState.APPROVED, TaskState.ASSIGNED, TaskState.FAILED},
    TaskState.FAILED: {TaskState.PENDING},
    TaskState.APPROVED: set(),
}


@dataclass
class RetryPolicy:
    max_attempts: int = 3
    backoff_seconds: float = 0.0


@dataclass
class TaskSpec:
    task_id: str
    project_id: str
    agent_id: str
    task_description: str
    input_context: dict = field(default_factory=dict)
    expected_output_schema: dict = field(default_factory=dict)
    dependencies: list = field(default_factory=list)
    acceptance_criteria: list = field(default_factory=list)
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["input_context"] = {k: v for k, v in d["input_context"].items() if k != "dependency_outputs"}
        return d


@dataclass
class AgentResult:
    task_id: str
    status: str  # "success" | "error"
    structured_output: dict = field(default_factory=dict)
    evidence: list = field(default_factory=list)
    validation_results: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    execution_metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)
