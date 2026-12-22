"""Pydantic v2 request and response schemas for the FastAPI backend and API clients."""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator

from validators.privacy import find_sensitive

DEFAULT_REQUIRED_CHAPTERS = [
    "purpose_scope",
    "roles",
    "recognition",
    "triage",
    "escalation",
    "handoff",
    "privacy",
    "review",
]


class ProjectCreateRequest(BaseModel):
    project_name: str = Field(..., min_length=2, max_length=120)
    sop_title: str = Field(..., min_length=3, max_length=200)
    organization_type: str = Field(..., min_length=2, max_length=120)
    target_audience: str = Field(default="Staff, wellbeing leads, and designated escalation responders", max_length=300)
    jurisdiction: str = Field(default="UNSPECIFIED", max_length=120)
    sop_scope: str = Field(
        default="Operational crisis response guidance for synthetic training and readiness scenarios.",
        min_length=5,
        max_length=1500,
    )
    required_chapters: list[str] = Field(default_factory=lambda: list(DEFAULT_REQUIRED_CHAPTERS))
    additional_requirements: str = Field(default="", max_length=2000)
    roles: list[str] = Field(
        default_factory=lambda: ["Frontline staff member", "Wellbeing lead", "Senior designated responder"]
    )
    provider: Literal["mock", "gemini", "openrouter"] = "mock"
    model: str = Field(default="mock-deterministic-v1", max_length=100)
    output_format: Literal["markdown", "json", "pdf", "all"] = "all"
    mock_mode: bool = True
    synthetic: bool = True

    @field_validator("synthetic")
    @classmethod
    def must_be_synthetic(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("Only synthetic scenarios are permitted (synthetic must be true).")
        return v

    @field_validator("roles")
    @classmethod
    def validate_roles(cls, v: list[str]) -> list[str]:
        cleaned = [r.strip() for r in v if r and r.strip()]
        if not cleaned:
            raise ValueError("At least one organizational role is required.")
        return cleaned

    @field_validator("required_chapters")
    @classmethod
    def validate_chapters(cls, v: list[str]) -> list[str]:
        cleaned = [c.strip() for c in v if c and c.strip()]
        mandatory = {"triage", "escalation", "handoff", "privacy"}
        missing = sorted(mandatory - set(cleaned))
        if missing:
            # Ensure mandatory core chapters are always present if user selected custom subset
            for m in missing:
                cleaned.append(m)
        return cleaned

    @model_validator(mode="after")
    def scan_for_sensitive_data(self) -> "ProjectCreateRequest":
        blob = " ".join(
            [
                self.project_name,
                self.sop_title,
                self.organization_type,
                self.target_audience,
                self.jurisdiction,
                self.sop_scope,
                self.additional_requirements,
                " ".join(self.roles),
            ]
        )
        kinds = find_sensitive(blob)
        if kinds:
            raise ValueError(
                f"Input appears to contain sensitive personal data ({', '.join(kinds)}). Use synthetic placeholders only."
            )
        return self


class ProjectResponse(BaseModel):
    project_id: str
    project_name: str
    sop_title: str
    organization_type: str
    target_audience: str
    jurisdiction: str
    sop_scope: str
    required_chapters: list[str]
    additional_requirements: str
    roles: list[str]
    provider: str
    model: str
    output_format: str
    mock_mode: bool
    synthetic: bool = True
    created_at: str
    updated_at: str


class SopInputHistoryItem(BaseModel):
    id: int
    project_id: str
    execution_id: str = ""
    action: str = "created"
    project_name: str
    sop_title: str
    organization_type: str
    target_audience: str = ""
    jurisdiction: str = "UNSPECIFIED"
    sop_scope: str = ""
    required_chapters: list[str] = Field(default_factory=list)
    additional_requirements: str = ""
    roles: list[str] = Field(default_factory=list)
    provider: str = "mock"
    model: str = "mock-deterministic-v1"
    output_format: str = "all"
    mock_mode: bool = True
    entered_at: str


class PipelineRunRequest(BaseModel):
    project_id: str = Field(..., min_length=1, max_length=64)
    provider: Literal["mock", "gemini", "openrouter"] | None = None
    model: str | None = None
    mock_mode: bool | None = None
    output_format: Literal["markdown", "json", "pdf", "all"] | None = None
    run_tests: bool = False
    require_human_approval: bool = True


class PipelineStartResponse(BaseModel):
    execution_id: str
    project_id: str
    status: str
    provider: str
    model: str
    mock_mode: bool
    message: str


class AgentStatusItem(BaseModel):
    task_id: str
    agent_id: str
    agent_name: str
    state: str
    stage: int = 0
    start_time: str | None = None
    completion_time: str | None = None
    duration_s: float = 0.0
    attempts: int = 0
    retry_count: int = 0
    depends_on: list[str] = Field(default_factory=list)
    validation_result: str = ""
    validation_details: dict[str, Any] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    tokens: int = 0


class PipelineStatusResponse(BaseModel):
    execution_id: str
    project_id: str
    sop_title: str = ""
    status: str
    provider: str
    model: str
    mock_mode: bool = True
    human_review_status: str = "PENDING"
    progress_percent: int = 0
    approved_tasks: int = 0
    total_tasks: int = 0
    started_at: str
    finished_at: str | None = None
    duration_s: float = 0.0
    agents: list[AgentStatusItem] = Field(default_factory=list)
    escalations: list[dict[str, Any]] = Field(default_factory=list)


class ExecutionLogItem(BaseModel):
    id: int | None = None
    ts: str
    level: str
    task_id: str = "-"
    agent_id: str = "-"
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ResearchSourceItem(BaseModel):
    source_id: str
    title: str
    organization: str
    publication_date: str | None = None
    publication_year: str | None = None
    document_version: str | None = None
    jurisdiction: str | None = None
    url: str | None = None
    url_is_landing_page: bool = False
    provision: str | None = None
    suggested_provision: str | None = None
    related_claims: list[str] = Field(default_factory=list)
    verification_status: str
    evidence_type: str
    flags: list[str] = Field(default_factory=list)
    reviewer_name: str | None = None
    verified_at: str | None = None
    review_notes: str | None = None
    discovered_by: str = "registry"
    legal_review_confirmed: bool = False
    legal_currency_notes: str | None = None
    url_check_status: str | None = None
    url_checked_at: str | None = None
    verification_history: list[dict[str, Any]] = Field(default_factory=list)


class SourceVerificationRequest(BaseModel):
    status: Literal["verified", "rejected", "unverified"]
    reviewer_name: str = Field(..., min_length=2, max_length=120)
    review_notes: str = Field(default="", max_length=2000)
    actor_type: str = Field(default="human", max_length=40)
    explicit_confirmation: bool = False
    url: str | None = Field(default=None, max_length=1000)
    provision: str | None = Field(default=None, max_length=500)
    url_is_landing_page: bool | None = None
    publication_year: str | None = Field(default=None, max_length=16)
    publication_date: str | None = Field(default=None, max_length=64)
    document_version: str | None = Field(default=None, max_length=120)
    jurisdiction: str | None = Field(default=None, max_length=120)
    legal_review_confirmed: bool | None = None
    legal_currency_notes: str | None = Field(default=None, max_length=1000)
    related_claims: list[str] | None = None

    @model_validator(mode="after")
    def no_sensitive(self) -> "SourceVerificationRequest":
        blob = " ".join(
            x for x in (self.reviewer_name, self.review_notes, self.legal_currency_notes or "") if x
        )
        kinds = find_sensitive(blob)
        if kinds:
            raise ValueError(f"Source review input appears to contain sensitive personal data ({', '.join(kinds)}).")
        return self


class SourceVerificationResponse(BaseModel):
    execution_id: str
    source: ResearchSourceItem
    message: str


class SourceUrlCheckRequest(BaseModel):
    accessible: bool = True
    http_status: int | None = None
    detail: str = Field(default="", max_length=300)


class ValidationReportResponse(BaseModel):
    execution_id: str
    validation_score: float = 0.0
    passed: bool = False
    rubric_results: list[dict[str, Any]] = Field(default_factory=list)
    missing_requirements: list[str] = Field(default_factory=list)
    citation_problems: list[str] = Field(default_factory=list)
    citation_warnings: list[str] = Field(default_factory=list)
    claim_traceability: list[dict[str, Any]] = Field(default_factory=list)
    unverified_sources: list[str] = Field(default_factory=list)
    safety_flags: list[dict[str, Any]] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    feedback: list[str] = Field(default_factory=list)
    audit_report: dict[str, Any] = Field(default_factory=dict)
    human_review_status: str = "PENDING"
    reviewer: str | None = None
    reviewer_comments: str | None = None
    reviewed_at: str | None = None


class DocumentSummary(BaseModel):
    document_id: str
    execution_id: str
    project_id: str
    title: str
    version: str = "1.0-DRAFT"
    format: str = "all"
    validation_status: str = "PENDING"
    available_formats: list[str] = Field(default_factory=list)
    created_at: str


class DocumentDetailResponse(DocumentSummary):
    chapters: list[dict[str, Any]] = Field(default_factory=list)
    source_citations: list[dict[str, Any]] = Field(default_factory=list)
    markdown_content: str = ""
    json_content: dict[str, Any] = Field(default_factory=dict)


class PipelineResultsResponse(BaseModel):
    execution_id: str
    project_id: str
    status: str
    human_review_status: str
    document: DocumentDetailResponse | None = None
    research_sources: list[ResearchSourceItem] = Field(default_factory=list)
    source_verification_history: list[dict[str, Any]] = Field(default_factory=list)
    validation_report: ValidationReportResponse | None = None
    qa_report: dict[str, Any] = Field(default_factory=dict)
    release_report: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, str] = Field(default_factory=dict)
    disclaimer: str = "AI-generated SOP content is not legal advice or clinical approval."


class HumanReviewRequest(BaseModel):
    reviewer: str = Field(default="Qualified Human Reviewer", min_length=2, max_length=120)
    comments: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def no_sensitive(self) -> "HumanReviewRequest":
        kinds = find_sensitive(self.reviewer + " " + self.comments)
        if kinds:
            raise ValueError(f"Review comments appear to contain sensitive personal data ({', '.join(kinds)}).")
        return self


class HumanReviewResponse(BaseModel):
    execution_id: str
    human_review_status: str
    pipeline_status: str
    reviewer: str
    comments: str
    reviewed_at: str
    message: str


class DashboardSummaryResponse(BaseModel):
    total_projects: int
    total_executions: int
    successful_executions: int
    failed_executions: int
    pending_human_reviews: int
    running_executions: int
    overall_pipeline_status: str
    latest_executions: list[dict[str, Any]] = Field(default_factory=list)


class SettingsResponse(BaseModel):
    provider: str
    model: str
    api_key_env: str
    api_key_configured: bool
    mock_mode: bool
    retry_max_attempts: int
    retry_backoff_seconds: float
    logging_level: str
    database_path: str
    qa_run_tests: bool


class SettingsUpdateRequest(BaseModel):
    provider: Literal["mock", "gemini", "openrouter"] | None = None
    model: str | None = Field(default=None, max_length=100)
    api_key_env: str | None = Field(default=None, max_length=80)
    mock_mode: bool | None = None
    retry_max_attempts: int | None = Field(default=None, ge=1, le=10)
    retry_backoff_seconds: float | None = Field(default=None, ge=0.0, le=30.0)
    logging_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] | None = None
    qa_run_tests: bool | None = None


class ConnectionTestResponse(BaseModel):
    ok: bool
    provider: str
    model: str
    api_key_env: str
    api_key_configured: bool
    message: str


class RagSearchRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=500)
    top_k: int = Field(default=4, ge=1, le=20)
    execution_id: str | None = None


class RagSearchResponse(BaseModel):
    backend: str
    collection: str
    query: str
    hits: list[dict[str, Any]] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str
    service: str = "crisis-sop-pipeline"
    provider: str
    mock_mode: bool
    database_ok: bool
    api_key_configured: bool
    safety_notice: str = "Synthetic scenarios only. Draft guidance requires qualified human review."
