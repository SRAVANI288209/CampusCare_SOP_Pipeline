from schemas.models import TaskSpec
from .base import BaseAgent

FUNCTIONAL = [
    ("FR-1", "Agent Manager orchestrates tasks through a dependency graph with enforced task states."),
    ("FR-2", "Nine specialised agents exchange a structured task/result contract."),
    ("FR-3", "LLM provider abstraction with a deterministic offline mock provider."),
    ("FR-4", "Research registry records source title, organisation, date, provision and URL with verification status."),
    ("FR-5", "SOP chapters are generated from a template with source references."),
    ("FR-6", "Every chapter receives a safety review (no diagnosis/treatment, human oversight, escalation)."),
    ("FR-7", "Every chapter is validated against a rubric; citations are traced to the registry."),
    ("FR-8", "Execution state persists in SQLite and interrupted runs can resume."),
    ("FR-9", "CLI reports progress, retries, tokens, estimated cost, duration and validation results."),
    ("FR-10", "AI interaction transcripts are exportable."),
]
NON_FUNCTIONAL = [
    ("NFR-1", "Deterministic, credential-free execution in mock mode."),
    ("NFR-2", "Sensitive data must not reach external LLM providers."),
    ("NFR-3", "All operations are traceable and auditable (events, transcripts)."),
    ("NFR-4", "Bounded retries; unresolved failures escalate to human review."),
    ("NFR-5", "Minimal dependencies (stdlib + Jinja2)."),
]
# (id, statement, implementing modules, verifying tests, status)
ACCEPTANCE = [
    ("AC-1", "Working multi-agent orchestration system", "orchestrator/", "tests/test_orchestrator.py, tests/test_e2e.py", "Implemented"),
    ("AC-2", "Clearly defined agent responsibilities", "agents/, docs/agent_reference.md", "tests/test_agents.py", "Implemented"),
    ("AC-3", "Complete SOP generation pipeline", "orchestrator/workflow.py, agents/", "tests/test_e2e.py", "Implemented"),
    ("AC-4", "Evidence-backed research", "research/source_registry.json, agents/research_agent.py", "tests/test_agents.py", "Partial: registry entries are unverified and need human confirmation"),
    ("AC-5", "Reliable citation traceability", "validators/citation.py", "tests/test_validators.py", "Implemented"),
    ("AC-6", "Structured output validation", "schemas/validation.py, validators/rubric.py", "tests/test_schemas.py, tests/test_validators.py", "Implemented"),
    ("AC-7", "Deterministic mock provider", "providers/mock_provider.py", "tests/test_providers.py, tests/test_e2e.py", "Implemented"),
    ("AC-8", "Configurable real LLM integration", "providers/gemini_provider.py", "tests/test_providers.py (offline checks only)", "Implemented but unverified against the live API"),
    ("AC-9", "Error handling and retry mechanisms", "orchestrator/agent_manager.py", "tests/test_resume_retry.py", "Implemented"),
    ("AC-10", "Automated unit and integration tests", "tests/", "tests/", "Implemented"),
    ("AC-11", "Operator and developer documentation", "docs/, README.md", "Manual review (release check verifies files exist)", "Implemented"),
    ("AC-12", "Reproducible execution", "providers/mock_provider.py, generators/", "tests/test_e2e.py (determinism)", "Implemented"),
    ("AC-13", "Exportable AI interaction transcripts", "orchestrator/state_manager.py, cli/main.py", "tests/test_orchestrator.py", "Implemented"),
    ("AC-14", "End-to-end demo with synthetic scenarios", "data/scenarios/, cli/main.py demo", "tests/test_e2e.py", "Implemented"),
]


class RequirementsAgent(BaseAgent):
    agent_id = "requirements_analyst"
    role = "Requirements Analyst"
    responsibilities = ["Identify functional and non-functional requirements",
                        "Identify missing information and assumptions",
                        "Create acceptance criteria", "Produce requirements_traceability.md"]
    output_schema = {"functional": "list[dict]", "non_functional": "list[dict]", "assumptions": "list[str]",
                     "missing_information": "list[str]", "acceptance_criteria": "list[dict]",
                     "traceability_file": "str"}

    def execute(self, task: TaskSpec, deps: dict):
        scn = task.input_context["scenario"]
        llm = self.ask_json(
            "requirements",
            f"For the synthetic scenario '{scn['name']}' ({scn['organisation_type']}), list assumptions and "
            "missing information needed to write a crisis-response SOP. JSON keys: assumptions, missing_information (lists of strings).",
            {"assumptions": "list[str]", "missing_information": "list[str]"}, {"scenario": scn})
        func = [{"id": i, "text": t} for i, t in FUNCTIONAL]
        nonf = [{"id": i, "text": t} for i, t in NON_FUNCTIONAL]
        ac = [{"id": i, "criterion": c, "implemented_by": m, "verified_by": t, "status": s}
              for i, c, m, t, s in ACCEPTANCE]
        lines = ["# Requirements Traceability", "",
                 "| ID | Criterion | Implemented by | Verified by | Status |", "|----|-----------|----------------|-------------|--------|"]
        lines += [f"| {a['id']} | {a['criterion']} | {a['implemented_by']} | {a['verified_by']} | {a['status']} |" for a in ac]
        lines += ["", "## Assumptions", ""] + [f"- {a}" for a in llm["assumptions"]]
        lines += ["", "## Missing information (needs human input)", ""] + [f"- {m}" for m in llm["missing_information"]]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        (self.output_dir / "requirements_traceability.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        out = {"functional": func, "non_functional": nonf, "assumptions": llm["assumptions"],
               "missing_information": llm["missing_information"], "acceptance_criteria": ac,
               "traceability_file": "requirements_traceability.md"}
        return out, [], {"acceptance_criteria_count": len(ac)}
