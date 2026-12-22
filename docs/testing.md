# Testing

```bash
pytest -v
```

| File | Covers |
|---|---|
| `tests/test_schemas.py` | Schema validation, malformed JSON parsing, state-machine transitions |
| `tests/test_providers.py` | Mock determinism, injected failures, privacy guard, Gemini offline config & response parsing checks, factory |
| `tests/test_validators.py` | Safety rules (including negation), structure rules, rubric, citation checker, privacy patterns |
| `tests/test_orchestrator.py` | Dependency graph/cycles, scheduler blocking, state transitions, scenario gate, transcripts |
| `tests/test_agents.py` | All 9 agents: requirements, research, architect, generation, safety, validation, QA, documentation, release |
| `tests/test_database.py` | SQLite initialization, versioned migrations idempotency, state persistence, secret exclusion |
| `tests/test_api.py` | All FastAPI endpoints, Pydantic validation, async runs, approve/reject, Markdown/JSON/PDF downloads, settings security |
| `tests/test_human_review.py` | Human approval gate, rejection blocking, resume gating |
| `tests/test_ui.py` | Gradio dashboard mounting on FastAPI and end-to-end execution via `ApiClient` |
| `tests/test_e2e.py` | All synthetic scenarios end to end, no-credentials, determinism, SOP guarantees, unsafe content stops release |
| `tests/test_resume_retry.py` | Transient and malformed retries, bounded retries + escalation, resume, crash recovery |
| `tests/test_web.py` | Legacy stdlib HTTP server smoke test (requires local loopback socket permissions) |

Note: Inside sandboxed environments where loopback TCP socket connections are disallowed, run:
```bash
pytest -v -k "not test_dashboard_runs_pipeline_over_http"
```
The QA agent executes the pytest suite with `CRISIS_SOP_IN_TEST=1` set to avoid recursion.
