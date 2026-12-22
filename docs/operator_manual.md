# Operator manual

## 1. Install
Python 3.11+, then `pip install -r requirements.txt`. See README for the quick start.

## 2. Create a scenario
Copy a file from `data/scenarios/` and edit. Required fields: `scenario_id`, `name`, `synthetic` (must be
`true`), `organisation_type`, `jurisdiction`, `roles` (3 roles recommended: frontline, lead, senior).
Scenarios containing email addresses, phone numbers or ID-like numbers are rejected. Never use real people
or organisations' confidential details.

## 3. Run
`python -m cli.main run --scenario data/scenarios/s2_workplace.json --run-id workplace-1`

Or start the FastAPI + Gradio dashboard:
`python -m cli.main serve`

Exit code 0 = all tasks approved; 1 = at least one task failed (read the printed table and
`outputs/<run-id>/execution_report.md`).

## 4. Read the outputs (`outputs/<run-id>/` and `outputs/<project-id>/<run-id>/`)
| File | Meaning |
|---|---|
| `SOP.md` / `sop/final_sop.md` | The assembled draft SOP (with source status labels & verification history) |
| `sop/final_sop.json` | Structured SOP JSON including source metadata, claim traceability & audit history |
| `sop/final_sop.pdf` | Formatted PDF draft SOP preserving source status & verification history |
| `chapters/*.md` | One file per chapter |
| `requirements_traceability.md` | Acceptance criteria -> modules -> tests, with honest status |
| `release_report.md` | Release checks (PASS / WARN / SKIPPED / FAIL) |
| `agent_reference.md` | Generated agent summary |
| `test_report.md` | Present when the QA agent ran the suite |
| `execution_report.json/.md`, `execution.log` | Progress, retries, tokens, cost, structured logs |

## 5. Human review & Strict Citation Policy (Mandatory)
AI-generated SOP content is **not legal advice or clinical approval**.

Before any operational use, an authorised human reviewer must:
1. Approve operational procedures and define all `[PLACEHOLDER: ...]` items (timeframes, risk criteria, retention).
2. Inspect every source in the **Research & Evidence Registry** tab (or via `POST /api/pipeline/{id}/sources/{source_id}/verify`).
   - All newly added or AI-discovered sources start as `unverified`.
   - Automated URL checks or AI suggestions do **not** verify a source.
   - To mark a source `verified`, the human reviewer must open the actual source document, enter a direct deep document URL (not an organisation homepage), enter the confirmed exact provision/section/page, provide their reviewer identity, and check the explicit human confirmation box.
   - For `legal` sources, human legal review confirming jurisdiction, legal authority, currency/amendments, and exact statutory provisions is required before marking `verified`.
   - Incorrect, unsuitable, or unsupported sources must be marked `rejected` with review notes (rejected sources block release if cited).
   - All source verification decisions and audit history are persisted in SQLite (`source_verification_history`) and preserved across retries and resumed executions.

## 6. Interrupted or failed runs
`python -m cli.main resume --run-id <id>`. Failures are listed under "ESCALATED TO HUMAN REVIEW".
Human source verification decisions recorded in SQLite are preserved on resume and retry.

## 7. Transcripts
`python -m cli.main export-transcripts --run-id <id>` -> `ai_interaction_log/<id>.md` and `.jsonl`.

## 8. Limitations
Mock mode produces fixed template content (it demonstrates the pipeline, not LLM quality). The starting source
registry entries (WHO, SAMHSA, Government of India) are intentionally `unverified` placeholders and must not be
relied upon until verified by a human reviewer. The pipeline is not an emergency service, nor is its output legal advice or clinical approval.
