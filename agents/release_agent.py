import json
from pathlib import Path

from research.registry import normalize_source
from schemas.errors import ReleaseBlocked
from schemas.models import TaskSpec
from .base import BaseAgent


class ReleaseAgent(BaseAgent):
    agent_id = "release_manager"
    role = "Release Manager"
    responsibilities = [
        "Verify acceptance criteria and deliverables",
        "Check test results, citation verification status, and safety findings",
        "Generate the release report",
        "Block release if a critical check fails or a chapter cites a rejected source",
    ]
    output_schema = {"release_approved": "bool", "checks": "list[dict]"}

    def execute(self, task: TaskSpec, deps: dict):
        checks = []

        def chk(name, status, detail=""):
            checks.append({"name": name, "status": status, "detail": detail})

        scn = task.input_context["scenario"]
        chk("Scenario is synthetic", "PASS" if scn.get("synthetic") is True else "FAIL")
        chk("Acceptance criteria defined", "PASS" if deps["requirements"]["acceptance_criteria"] else "FAIL")
        chk(
            "No critical safety findings",
            "PASS" if deps["safety"]["critical_count"] == 0 else "FAIL",
            f"{deps['safety']['critical_count']} critical, {deps['safety']['major_count']} major",
        )
        chk("Validation passed", "PASS" if deps["validation"]["passed"] else "FAIL")
        chapters = deps["generation"]["chapters"]
        chk(
            "All chapters carry human-review marker",
            "PASS" if all(c.get("human_review_required") is True for c in chapters) else "FAIL",
        )
        if task.input_context.get("require_human_review"):
            hr = task.input_context.get("human_review_status", "PENDING")
            chk("Qualified human review approved", "PASS" if hr == "APPROVED" else "FAIL", f"status={hr}")

        qa = deps["qa"]["status"]
        chk(
            "Automated tests",
            {"passed": "PASS", "failed": "FAIL"}.get(qa, "SKIPPED"),
            f"{deps['qa']['tests_run']} tests: {deps['qa']['summary']}",
        )
        for f in ("SOP.md", "requirements_traceability.md", "agent_reference.md"):
            chk(f"Deliverable present: {f}", "PASS" if (self.output_dir / f).exists() else "FAIL")

        structured_dir = task.input_context.get("structured_dir")
        if structured_dir:
            sdir = Path(structured_dir)
            for rel in ("sop/final_sop.md", "sop/final_sop.json", "sop/final_sop.pdf"):
                chk(f"Export artifact present: {rel}", "PASS" if (sdir / rel).exists() else "FAIL")
            for docf in (
                "documentation/operator_manual.md",
                "documentation/developer_manual.md",
                "documentation/architecture.md",
                "documentation/agent_reference.md",
                "documentation/testing.md",
            ):
                chk(f"Documentation present: {docf}", "PASS" if (sdir / docf).exists() else "FAIL")

        persisted = task.input_context.get("persisted_sources")
        if persisted:
            norm = [normalize_source(s) for s in persisted]
            cited_ids = {r for c in chapters for r in c.get("references", [])}
            rejected_cited = sorted(s["source_id"] for s in norm if s["source_id"] in cited_ids and s["status"] == "rejected")
            unv = sorted(s["source_id"] for s in norm if s["status"] != "verified")
        else:
            rejected_cited = []
            unv = deps["validation"]["unverified_sources"]

        chk(
            "No rejected sources cited",
            "FAIL" if rejected_cited else "PASS",
            f"rejected cited: {', '.join(rejected_cited)}" if rejected_cited else "",
        )
        chk(
            "Sources verified by a human",
            "WARN" if unv else "PASS",
            f"unverified: {', '.join(unv)}" if unv else "all sources human-verified",
        )
        approved = not any(c["status"] == "FAIL" for c in checks)
        lines = [
            "# Release report",
            "",
            f"Decision: **{'APPROVED FOR HUMAN REVIEW' if approved else 'BLOCKED'}**",
            "",
            "| Check | Status | Detail |",
            "|-------|--------|--------|",
        ]
        lines += [f"| {c['name']} | {c['status']} | {c['detail']} |" for c in checks]
        lines += [
            "",
            "Release means the draft may go to qualified human reviewers. It is not an operational approval.",
            "AI-generated SOP content is not legal advice or clinical approval.",
        ]
        (self.output_dir / "release_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

        if structured_dir:
            rel_dir = Path(structured_dir) / "release"
            rel_dir.mkdir(parents=True, exist_ok=True)
            (rel_dir / "release_report.json").write_text(
                json.dumps(
                    {
                        "release_approved": approved,
                        "checks": checks,
                        "disclaimer": "AI-generated SOP content is not legal advice or clinical approval.",
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

        if not approved:
            raise ReleaseBlocked("Release blocked: " + "; ".join(c["name"] for c in checks if c["status"] == "FAIL"))
        return {"release_approved": True, "checks": checks}, [], {"checks": len(checks)}
