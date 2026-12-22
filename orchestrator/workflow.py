"""Static workflow definition: (task key, agent class, dependencies)."""
from agents import (RequirementsAgent, ResearchAgent, SOPArchitectAgent, GenerationAgent, SafetyAgent,
                    ValidationAgent, QAAgent, DocumentationAgent, ReleaseAgent)

WORKFLOW = [
    ("requirements", RequirementsAgent, []),
    ("research", ResearchAgent, []),
    ("architect", SOPArchitectAgent, ["requirements", "research"]),
    ("generation", GenerationAgent, ["architect", "research"]),
    ("safety", SafetyAgent, ["generation"]),
    ("validation", ValidationAgent, ["architect", "generation", "safety", "research"]),
    ("qa", QAAgent, ["validation"]),
    ("documentation", DocumentationAgent, ["validation", "generation", "research"]),
    ("release", ReleaseAgent, ["requirements", "generation", "safety", "validation", "qa", "documentation"]),
]

DESCRIPTIONS = {
    "requirements": "Analyse requirements, assumptions, acceptance criteria; write requirements_traceability.md",
    "research": "Load and flag authoritative sources from the curated registry",
    "architect": "Design SOP chapter structure, decision points and escalation pathways",
    "generation": "Generate SOP chapters from approved structure and research",
    "safety": "Review chapters for unsafe, ambiguous or clinical content",
    "validation": "Validate chapters against the rubric and verify citation traceability",
    "qa": "Run the automated test suite and produce the test report",
    "documentation": "Assemble the final SOP and agent reference",
    "release": "Verify acceptance and deliverables; approve or block release",
}
