# Agent reference

Each agent receives a `TaskSpec` and returns an `AgentResult`. Output schemas are enforced by the manager.
A generated copy of this reference is written to `outputs/<run>/agent_reference.md`.

| Task key | Agent | Depends on | Main output |
|---|---|---|---|
| requirements | Requirements Analyst | none | functional / non-functional requirements, assumptions, 14 acceptance criteria, `requirements_traceability.md` |
| research | Research and Evidence Agent | none | sources from the curated registry with flags; never invents citations |
| architect | SOP Architect | requirements, research | chapter plan with roles, decision points, escalation paths |
| generation | Content Generation Agent | architect, research | chapter content (steps, decision tables, checklists, references) + rendered chapter files |
| safety | Risk and Safety Agent | generation | findings with severity; `passed` flag |
| validation | Validation Agent | architect, generation, safety, research | rubric + citation trace; fails (non-retryable) with actionable feedback |
| qa | QA and Testing Agent | validation | runs the test suite, writes `test_report.md` (or `skipped`) |
| documentation | Documentation Agent | validation, generation, research | `SOP.md`, `agent_reference.md` |
| release | Release Manager | all of the above | release checks; blocks on any FAIL; writes `release_report.md` |

Role boundaries: only the Safety agent reports safety findings; only the Validation agent decides chapter
validity; only the Release agent can block release; only the manager approves tasks.
