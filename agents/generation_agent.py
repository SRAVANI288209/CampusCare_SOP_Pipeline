from generators.renderer import render_chapter
from research.registry import normalize_source
from schemas.errors import MalformedOutputError
from schemas.models import TaskSpec
from validators.imminent_risk import add_step
from .base import BaseAgent

CONTENT_SCHEMA = {
    "purpose": "str",
    "steps": "list[dict]",
    "checklist": "list[str]",
    "decision_table": "list[dict]",
    "references": "list[str]",
    "jurisdiction_placeholders": "list[str]",
    "human_review_required": "bool",
    "claims": "?list[dict]",
}


class GenerationAgent(BaseAgent):
    agent_id = "content_generation"
    role = "Content Generation Agent"
    responsibilities = [
        "Generate SOP chapters from approved structure and research",
        "Follow one consistent template",
        "Attach source references without fabricating or upgrading unverified sources",
        "Generate checklists, decision tables, and claim traceability entries",
    ]
    output_schema = {"chapters": "list[dict]", "chapter_files": "list[str]"}

    def execute(self, task: TaskSpec, deps: dict):
        scn = task.input_context["scenario"]
        raw_sources = task.input_context.get("persisted_sources") or deps["research"]["sources"]
        sources = [normalize_source(s) for s in raw_sources]
        by_id = {s["source_id"]: s for s in sources}
        allowed_ids = [s["source_id"] for s in sources if s["status"] != "rejected"]
        plan = deps["architect"]["chapters"]
        chapters, files = [], []
        (self.output_dir / "chapters").mkdir(parents=True, exist_ok=True)
        for n, ch in enumerate(plan, 1):
            prompt = (
                f"Write the SOP chapter '{ch['title']}' (id {ch['id']}) for '{scn['name']}'. "
                f"Purpose: {ch['purpose']}. Roles: {ch['roles']}. Allowed source ids: {allowed_ids}. "
                "Never invent citations, URLs, or legal provisions, and never present unverified guidance as a legal obligation. "
                "JSON keys: purpose, steps[{step,owner,human_approval_required}], checklist[str], "
                "decision_table[{condition,risk_level(low|moderate|high|unknown),action,escalate_to,human_decision_required}], "
                "references[source ids], claims[{claim_id,claim_text,claim_type(guidance|legal|factual|operational),source_ids}], "
                "jurisdiction_placeholders[str], human_review_required(true). "
                "Use placeholders for unknown timeframes, criteria and legal obligations."
            )
            content = self.ask_json("generate_chapter", prompt, CONTENT_SCHEMA, {"scenario": scn, "chapter": ch})
            full = {"id": ch["id"], "title": ch["title"], **content}
            unknown = [r for r in full["references"] if r not in by_id]
            if unknown:  # keep invented citations out of downstream agents
                raise MalformedOutputError(f"chapter '{ch['id']}' cites unknown sources {unknown}")
            rejected = [r for r in full["references"] if by_id[r]["status"] == "rejected"]
            if rejected:
                raise MalformedOutputError(f"chapter '{ch['id']}' cites rejected sources {rejected}")
            add_step([full])
            chapters.append(full)
            fname = f"chapters/{n:02d}_{ch['id']}.md"
            (self.output_dir / fname).write_text(render_chapter(full, n, by_id), encoding="utf-8")
            files.append(fname)
        return {"chapters": chapters, "chapter_files": files}, [], {"chapters_generated": len(chapters)}
