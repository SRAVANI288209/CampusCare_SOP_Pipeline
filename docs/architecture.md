# Architecture

```
Gradio UI (ui/app.py)
   │  (HTTP via ui/api_client.py — zero business logic in UI)
   ▼
FastAPI REST Backend (api/app.py -> api/service.py)
   │
   ▼
AgentManager (orchestrator/agent_manager.py) -> TaskScheduler (thread pool over DependencyGraph)
   │                                                 │
   │                                                 └─> Agent -> RecordingProvider -> GuardedProvider -> LLMProvider
   ▼
StateManager (SQLite + versioned migrations in database/migrations.py):
  projects, runs, tasks, execution_logs, events, transcripts, escalations,
  research_sources, documents, validation_reports, human_reviews, release_reports, app_settings
```

## Workflow (deterministic DAG + Human Review Gate)

```
requirements ─┐
              ├─> architect ─> generation ─> safety ─> validation ─> [Human Review Gate] ─> qa ───────────┐
research ─────┘        └─────────────┘                                                      └─> documentation ─> release
```

- `requirements` and `research` run concurrently. A task starts only when every dependency is `APPROVED`.
- **Conditional branches:**
  - **Validation failure:** If `validation` fails (rubric error, citation problem, contradiction, or critical safety finding), downstream `qa`, `documentation`, and `release` remain blocked (`PENDING`) and the run ends `FAILED` with a persisted `validation_report.json`.
  - **Human rejection:** When `require_human_review=True`, execution pauses at `AWAITING_HUMAN_REVIEW` after `validation` succeeds and exports a draft SOP preview bundle. Calling `POST /api/pipeline/{execution_id}/reject` marks the run `REJECTED`, blocks downstream stages, and records a blocked release report.
  - **QA failure / Release blocking:** Calling `POST /api/pipeline/{execution_id}/approve` resumes `qa`, `documentation`, and `release`. If `qa` fails or critical checks fail, `ReleaseAgent` raises `ReleaseBlocked` and marks the run `FAILED`.

## Task states

`PENDING -> ASSIGNED -> IN_PROGRESS -> REVIEW -> APPROVED | FAILED`. A retry goes back to `ASSIGNED`.
`FAILED -> PENDING` is allowed only by the resume recovery path. `APPROVED` is terminal. Illegal
transitions raise `InvalidTransition`. Agents cannot approve their own work: only `AgentManager` moves a
task `REVIEW -> APPROVED`, after validating `structured_output` against the agent's declared schema.
Downstream agents can only read outputs of `APPROVED` tasks (`StateManager.get_approved_output`).

## Contracts

- **API Schemas (`schemas/api_models.py`):** Pydantic v2 models validate all REST requests and responses, enforce `synthetic=True`, and reject personal data at entry.
- **Orchestrator Contracts (`schemas/models.py`):** `TaskSpec` and `AgentResult` govern agent execution and validation via `schemas/validation.py`.

## Providers

Agents call only `LLMProvider.complete(LLMRequest)`. `MockProvider` is deterministic and dispatches on the
request `tag`; `GeminiProvider` ignores `context` (structured hints for the mock) so nothing extra leaves
the machine. `GuardedProvider` blocks prompts containing sensitive-looking data for any provider with
`external = True`. API keys are read strictly from environment variables and never persisted or returned by API responses.

## Structured Output Layout

For every project and execution, artifacts are written under `outputs/<project_id>/<execution_id>/`:

```
outputs/<project_id>/<execution_id>/
├── sop/
│   ├── final_sop.md
│   ├── final_sop.json
│   └── final_sop.pdf
├── research/
│   └── source_registry.json
├── validation/
│   └── validation_report.json
├── qa/
│   └── test_report.json
├── documentation/
│   ├── operator_manual.md
│   ├── developer_manual.md
│   ├── architecture.md
│   ├── agent_reference.md
│   └── testing.md
└── release/
    └── release_report.json
```
