from pathlib import Path

from config import ROOT
from generators.renderer import export_sop_bundle, render_sop
from research.registry import normalize_source
from schemas.models import TaskSpec
from .base import BaseAgent


class DocumentationAgent(BaseAgent):
    agent_id = "documentation"
    role = "Documentation Agent"
    responsibilities = [
        "Assemble the final SOP document (Markdown, JSON, PDF) preserving source status and verification history",
        "Generate operator manual, developer manual, architecture, agent reference, and testing docs",
        "Document responsibilities, inputs and outputs of every agent",
    ]
    output_schema = {"files": "list[str]"}

    def execute(self, task: TaskSpec, deps: dict):
        from orchestrator.workflow import WORKFLOW

        scn = task.input_context["scenario"]
        chapters = deps["generation"]["chapters"]
        raw_sources = task.input_context.get("persisted_sources") or deps["research"]["sources"]
        sources = [normalize_source(s) for s in raw_sources]
        verification_history = task.input_context.get("verification_history") or []
        val_info = deps.get("validation", {})
        val_passed = val_info.get("passed", False)
        val_status = "VALIDATED" if val_passed else "PENDING"
        claim_trace = val_info.get("claim_traceability") or []
        citation_warnings = val_info.get("citation_warnings") or []

        sop = render_sop(
            scn,
            chapters,
            sources,
            verification_history=verification_history,
            claim_traceability=claim_trace,
            citation_warnings=citation_warnings,
        )
        self.output_dir.mkdir(parents=True, exist_ok=True)
        (self.output_dir / "SOP.md").write_text(sop, encoding="utf-8")

        lines = ["# Agent reference (generated)", ""]
        for key, cls, dep in WORKFLOW:
            lines += [
                f"## {cls.role} (`{cls.agent_id}`, task `{key}`)",
                "",
                f"- Depends on: {', '.join(dep) or 'nothing'}",
            ]
            lines += [f"- Responsibility: {r}" for r in cls.responsibilities]
            lines += ["- Output schema: `" + ", ".join(f"{k}:{v}" for k, v in cls.output_schema.items()) + "`", ""]
        agent_ref_text = "\n".join(lines)
        (self.output_dir / "agent_reference.md").write_text(agent_ref_text, encoding="utf-8")

        exported_files = ["SOP.md", "agent_reference.md"]
        structured_dir = task.input_context.get("structured_dir")
        if structured_dir:
            sdir = Path(structured_dir)
            bundle = export_sop_bundle(
                sdir / "sop",
                scn,
                chapters,
                sources,
                validation_status=val_status,
                version="1.0-DRAFT",
                verification_history=verification_history,
                claim_traceability=claim_trace,
                citation_warnings=citation_warnings,
            )
            exported_files.extend([str(p.relative_to(sdir)) for p in bundle.values()])

            doc_dir = sdir / "documentation"
            doc_dir.mkdir(parents=True, exist_ok=True)
            (doc_dir / "agent_reference.md").write_text(agent_ref_text, encoding="utf-8")
            for fname in ("operator_manual.md", "developer_manual.md", "architecture.md", "testing.md"):
                src_doc = ROOT / "docs" / fname
                if src_doc.exists():
                    (doc_dir / fname).write_text(src_doc.read_text(encoding="utf-8"), encoding="utf-8")
                else:
                    (doc_dir / fname).write_text(f"# {fname.replace('_', ' ').title()}\n\nGenerated for {scn.get('name')}.\n", encoding="utf-8")
                exported_files.append(f"documentation/{fname}")
            exported_files.append("documentation/agent_reference.md")

        return {"files": exported_files}, [], {"sop_chars": len(sop)}
