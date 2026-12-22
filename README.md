# Crisis SOP Pipeline

A multi-agent web application and orchestration pipeline that drafts **Mental Wellness Crisis Response Standard Operating Procedures** from **synthetic scenarios**, featuring:

- **FastAPI** backend REST API (`api/app.py`, `api/service.py`) with **Pydantic v2** schemas (`schemas/api_models.py`)
- **Gradio** calm light dashboard (teal accent, status colours only) (`ui/app.py`, `ui/theme.py`) communicating exclusively with the backend via `ui/api_client.py`
- **AgentManager** + 9 specialised agents (`agents/`) with explicit task states (`PENDING`, `ASSIGNED`, `IN_PROGRESS`, `REVIEW`, `APPROVED`, `FAILED`)
- **Human-in-the-loop review gate** (`/approve`, `/reject`) between Validation and QA/Documentation/Release
- **SQLite** persistence with versioned schema migrations (`database/migrations.py`)
- **Deterministic MockProvider** (offline, zero credentials required) & configurable **GeminiProvider** (`GEMINI_API_KEY`) with privacy scanning (`providers/guard.py`)
- **Jinja2** templates + **Markdown, JSON, and PDF export** (`generators/renderer.py`, `generators/pdf_export.py`)

> **Safety notice.** All output is draft operational guidance that requires qualified human review.
> This is not an emergency service, gives no diagnosis or treatment guidance, never contacts anyone,
> and asserts no jurisdiction-specific legal obligations. Use synthetic scenarios only.

## Quick start (no API key, no network needed)

Requires Python 3.11+.

```bash
cd crisis-sop-pipeline
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python -m cli.main init-db                               # creates database/crisis_sop.db + seeds synthetic projects
pytest -q                                                # runs the automated test suite
python app.py                                            # launches FastAPI API + Gradio dashboard at http://127.0.0.1:8000
```

You can also start the application via the CLI:

```bash
python -m cli.main serve                                 # FastAPI + Gradio dashboard on http://127.0.0.1:8000
python -m cli.main serve --api-only                      # FastAPI REST API only (docs at /docs)
python -m cli.main run --run-id my-first-run             # CLI pipeline run (mock mode)
python -m cli.main demo                                  # Run all synthetic scenarios
```

Results appear under `outputs/<project_id>/<execution_id>/` (`sop/final_sop.md`, `sop/final_sop.json`, `sop/final_sop.pdf`, `research/source_registry.json`, `validation/validation_report.json`, `qa/test_report.json`, `documentation/`, `release/release_report.json`) and AI transcripts under `ai_interaction_log/<run_id>.md|.jsonl`.

## Dashboard Pages

1. **Dashboard**: Project/execution KPIs, pending human reviews, latest execution history, overall pipeline status.
2. **Create SOP Project**: Configure synthetic project metadata, required chapters, provider, model, output format, and mock mode, then click **Generate SOP**.
3. **Agent Execution Monitor**: Live status of all 9 agents, task IDs, timestamps, durations, retry counts, validation results, escalations, and execution logs.
4. **Research and Evidence**: Source registry table with title, organisation, date, URL, provision, verification status, evidence type, and flags.
5. **SOP Document Preview**: View generated chapters, citations, checklists, structured JSON, and export Markdown, JSON, or PDF.
6. **Validation and Safety Review**: Validation score, rubric breakdown, missing requirements, citation problems, safety flags, contradictions, and **Approve / Reject** actions.
7. **Execution History**: Inspect past SQLite runs, resume interrupted runs, and download execution reports.
8. **Settings**: Configure provider, model, API key env var name (secret values are never exposed), mock mode, retry policy, logging level, and database status.

## Backend API Endpoints

- `POST /api/projects`, `GET /api/projects`, `GET /api/projects/{project_id}`
- `POST /api/pipeline/run`, `GET /api/pipeline/{execution_id}/status`, `GET /api/pipeline/{execution_id}/agents`, `GET /api/pipeline/{execution_id}/logs`, `GET /api/pipeline/{execution_id}/results`
- `POST /api/pipeline/{execution_id}/approve`, `POST /api/pipeline/{execution_id}/reject`, `POST /api/pipeline/{execution_id}/resume`
- `GET /api/documents/{document_id}`, `GET /api/documents/{document_id}/download?format=markdown|json|pdf`
- `GET /api/dashboard/summary`, `GET /api/executions`, `GET /api/executions/{execution_id}/report`, `GET /api/settings`, `PUT /api/settings`, `GET /api/health`

## Using a real LLM (optional)

Place your Gemini API key in `.env` at the repository root (see `.env.example`, gitignored):

```dotenv
GEMINI_API_KEY=your-gemini-api-key
```

Or export it in your shell before running:

```bash
export GEMINI_API_KEY=...            # never commit or expose keys
python app.py
```

Prompts are scanned for personal data (email, phone, SSN-like, Aadhaar-like numbers) by `GuardedProvider` and blocked before leaving the machine. API keys are read from `.env` / environment variables only and are never persisted to SQLite, returned by API responses, or shown in the UI.

## Documentation

- `docs/architecture.md` — System architecture, DAG workflow, human review gate, and persistence
- `docs/operator_manual.md` — Operator guide
- `docs/developer_manual.md` — Developer & extension guide
- `docs/agent_reference.md` — Detailed agent specifications
- `docs/testing.md` — Automated test coverage
- `docs/troubleshooting.md` — Troubleshooting guide
- `docs/final_assessment_report.md` — Verification results and acceptance status
