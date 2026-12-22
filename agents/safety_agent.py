from schemas.models import TaskSpec
from validators.safety_patterns import review_chapter
from .base import BaseAgent

FINDING_SCHEMA = {"findings": "list[dict]"}


class SafetyAgent(BaseAgent):
    agent_id = "risk_safety"
    role = "Risk and Safety Agent"
    responsibilities = ["Detect unsafe/ambiguous instructions", "Check escalation and uncertainty paths",
                        "Check privacy risks and clinical/diagnostic claims", "Ensure human oversight for high-risk decisions"]
    output_schema = {"findings": "list[dict]", "critical_count": "int", "major_count": "int", "passed": "bool"}

    def execute(self, task: TaskSpec, deps: dict):
        chapters = deps["generation"]["chapters"]
        findings = []
        for ch in chapters:
            findings.extend(review_chapter(ch))  # deterministic rules: authoritative
        llm = self.ask_json("safety_review",
                            "Review these SOP chapters for unsafe, ambiguous or clinical content. Report only genuine issues. "
                            "JSON key: findings (list of {chapter_id,severity(critical|major|minor),rule,detail}).",
                            FINDING_SCHEMA, {"chapters": [c["id"] for c in chapters]})
        for f in llm["findings"]:
            f.setdefault("severity", "major")
            f.setdefault("excerpt", "")
            f["source"] = "llm_review"
            findings.append(f)
        crit = sum(1 for f in findings if f["severity"] == "critical")
        major = sum(1 for f in findings if f["severity"] == "major")
        out = {"findings": findings, "critical_count": crit, "major_count": major, "passed": crit == 0}
        return out, [], {"critical": crit, "major": major}
