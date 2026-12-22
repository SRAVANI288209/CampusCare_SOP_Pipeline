from schemas.errors import MalformedOutputError
from schemas.models import TaskSpec
from .base import BaseAgent

CHAPTER_SCHEMA = {"id": "str", "title": "str", "purpose": "str", "roles": "list[str]",
                  "decision_points": "list[str]", "escalation_paths": "list[str]", "source_ids": "list[str]"}
REQUIRED_CHAPTERS = {"escalation", "handoff", "triage", "privacy"}


class SOPArchitectAgent(BaseAgent):
    agent_id = "sop_architect"
    role = "SOP Architect"
    responsibilities = ["Design chapter structure", "Define decision points and escalation pathways",
                        "Define responsibilities and role boundaries", "Include documentation and handoff"]
    output_schema = {"chapters": "list[dict]"}

    def execute(self, task: TaskSpec, deps: dict):
        from schemas.validation import validate_against
        scn = task.input_context["scenario"]
        source_ids = [s["source_id"] for s in deps["research"]["sources"]]
        data = self.ask_json(
            "architect",
            f"Design the chapter structure of a crisis-response SOP for '{scn['name']}' with roles {scn['roles']}. "
            f"Only use these source ids: {source_ids}. Chapters must include escalation, handoff, triage and privacy. "
            "JSON key: chapters (list of {id,title,purpose,roles,decision_points,escalation_paths,source_ids}).",
            {"chapters": "list[dict]"}, {"scenario": scn, "source_ids": source_ids})
        errs = []
        for i, ch in enumerate(data["chapters"], 1):
            errs += [f"chapter {i}: {e}" for e in validate_against(ch, CHAPTER_SCHEMA)]
        ids = [c.get("id") for c in data["chapters"]]
        missing = REQUIRED_CHAPTERS - set(ids)
        if missing:
            errs.append(f"missing required chapters: {sorted(missing)}")
        if len(ids) != len(set(ids)):
            errs.append("duplicate chapter ids")
        if errs:
            raise MalformedOutputError("; ".join(errs))
        return data, [], {"chapter_count": len(ids)}
