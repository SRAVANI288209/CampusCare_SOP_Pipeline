"""Publication gate. Usage: python -m validators.publish_gate audit.json final_sop.json"""
import json
import re
import sys
from pathlib import Path

from validators.imminent_risk import check as check_risk

ROOT = Path(__file__).resolve().parents[1]
# AGREE II domains: each needs human-supplied evidence in research/publication.json
AGREE_II = ["scope_and_purpose", "stakeholder_involvement", "rigour_of_development",
            "clarity_of_presentation", "applicability", "editorial_independence"]
WELLNESS = re.compile(r"mental|wellbeing|wellness|crisis|distress", re.I)
OFF_TOPIC = re.compile(r"attendance|payroll|admission|examination", re.I)


def check(report: dict, sources: list, publication: dict, chapters: list | None = None) -> dict:
    marks = report.get("chapter_mark_audit") or report.get("audit_report", {}).get("chapter_mark_audit") or []
    subs = [s for c in marks for s in c.get("final_subtasks", [])]
    text = " ".join(str(s.get("exact_quote", "")) for s in subs) or json.dumps(chapters or report.get("rubric_results", []))
    errs = []
    score = float(report.get("avg_chapter_rubric_score") or 0)
    if score < float(report.get("rubric_threshold") or 95):
        errs.append(f"Average score {score} is below threshold (report says passed={report.get('passed')})")
    if not subs:
        errs.append("No subtask-level marks")
    unverified = sum(s.get("status") == "CANNOT_VERIFY" for s in subs)
    if unverified:
        errs.append(f"{unverified}/{len(subs)} subtasks are CANNOT_VERIFY")
    bad = sum(str(s.get("exact_quote")) in ("True", "False") for s in subs)
    if bad:
        errs.append(f"{bad} subtasks quote True/False instead of chapter text")
    if report.get("audit_report", {}).get("auditor_provider") == "mock":
        errs.append("Auditor is mock: no model checked the content")
    topic = OFF_TOPIC.search(text)
    if topic:
        errs.append(f"Off-topic content for a mental wellness SOP: '{topic.group()}'")
    elif not WELLNESS.search(text):
        errs.append("No mental wellness content found")
    for s in sources:
        missing = [k for k in ("passage", "provision") if not s.get(k)]
        if s.get("status") != "verified" or missing:
            errs.append(f"{s.get('source_id')}: status={s.get('status')}, missing={missing}")
    errs += [f"AGREE II: no evidence for {d}" for d in AGREE_II if not publication.get(d)]
    return {"publishable": not errs, "blockers": errs}


def check_report(report: dict, sources: list | None = None, chapters: list | None = None) -> dict:
    def load(name, default):
        p = ROOT / "research" / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
    if sources is None:
        data = load("source_registry.json", [])
        sources = data if isinstance(data, list) else data.get("sources", [])
    result = check(report, sources, load("publication.json", {}), chapters)
    risk = check_risk(chapters or [])
    result["imminent_risk_action"] = risk
    if risk["status"] == "FAIL":
        result["blockers"].insert(0, f"imminent_risk_action: {risk['reason']}")
        result["publishable"] = False
    return result


if __name__ == "__main__":
    read = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
    sop = read(sys.argv[2]) if len(sys.argv) > 2 else {}
    result = check_report(read(sys.argv[1]), chapters=sop.get("chapters"))
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["publishable"] else 1)
