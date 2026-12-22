"""Rubric validation of generated SOP chapters."""
from schemas.validation import validate_against

CHAPTER_SCHEMA = {
    "id": "str", "title": "str", "purpose": "str",
    "steps": "list[dict]", "checklist": "list[str]", "decision_table": "list[dict]",
    "references": "list[str]", "jurisdiction_placeholders": "list[str]",
    "human_review_required": "bool", "claims": "?list[dict]",
}
STEP_SCHEMA = {"step": "str", "owner": "str", "human_approval_required": "bool"}
ROW_SCHEMA = {"condition": "str", "risk_level": "str", "action": "str",
              "escalate_to": "str", "human_decision_required": "bool"}
RISK_LEVELS = {"low", "moderate", "high", "unknown"}


def validate_chapter(ch: dict, registry_ids: set) -> list:
    errs = validate_against(ch, CHAPTER_SCHEMA)
    if errs:
        return errs
    if not ch["purpose"].strip():
        errs.append("purpose is empty")
    if not ch["steps"]:
        errs.append("no procedure steps")
    if not ch["checklist"]:
        errs.append("no checklist items")
    if not ch["decision_table"]:
        errs.append("no decision table rows")
    for i, s in enumerate(ch["steps"], 1):
        errs += [f"step {i}: {e}" for e in validate_against(s, STEP_SCHEMA)]
    for i, r in enumerate(ch["decision_table"], 1):
        errs += [f"decision row {i}: {e}" for e in validate_against(r, ROW_SCHEMA)]
        if r.get("risk_level") not in RISK_LEVELS:
            errs.append(f"decision row {i}: invalid risk_level '{r.get('risk_level')}'")
    if ch["human_review_required"] is not True:
        errs.append("human_review_required must be true")
    for ref in ch["references"]:
        if ref not in registry_ids:
            errs.append(f"unknown source reference '{ref}'")
    if not ch["references"]:
        errs.append("no source references")
    return errs


def validate_set(chapters: list, planned_ids: list) -> list:
    errs = []
    ids = [c.get("id") for c in chapters]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        errs.append(f"duplicate chapter ids: {sorted(dup)}")
    missing = [i for i in planned_ids if i not in ids]
    if missing:
        errs.append(f"planned chapters not generated: {missing}")
    return errs


def score_chapter(ch: dict, registry_ids: set) -> dict:
    """Compute a detailed per-chapter rubric score (0-100) across 7 quality criteria."""
    errs = validate_chapter(ch, registry_ids)
    criteria: list[dict] = []

    def add(name: str, max_pts: float, passed: bool, note: str, earned: float | None = None):
        pts = max_pts if passed else (0.0 if earned is None else max(0.0, min(max_pts, earned)))
        criteria.append({"name": name, "score": round(pts, 1), "max_score": max_pts, "passed": bool(passed), "note": note})

    schema_errs = validate_against(ch, CHAPTER_SCHEMA)
    add(
        "Schema & Metadata",
        15.0,
        not schema_errs,
        "All required fields present" if not schema_errs else "; ".join(schema_errs[:3]),
    )

    purpose = str(ch.get("purpose") or "").strip() if isinstance(ch.get("purpose"), str) else ""
    add(
        "Purpose Clarity",
        10.0,
        len(purpose) >= 10,
        f"Purpose length: {len(purpose)} chars" if len(purpose) >= 10 else "Purpose is missing or too brief",
    )

    steps = ch.get("steps") if isinstance(ch.get("steps"), list) else []
    bad_steps = [i for i, s in enumerate(steps, 1) if validate_against(s, STEP_SCHEMA)]
    steps_ok = bool(steps) and not bad_steps
    add(
        "Procedure Steps & Ownership",
        20.0,
        steps_ok,
        f"{len(steps)} valid step(s) with owners" if steps_ok else (
            "No procedure steps" if not steps else f"Invalid step schema at positions {bad_steps[:3]}"
        ),
        earned=10.0 if (steps and bad_steps) else 0.0,
    )

    drows = ch.get("decision_table") if isinstance(ch.get("decision_table"), list) else []
    bad_rows = [
        i for i, r in enumerate(drows, 1)
        if validate_against(r, ROW_SCHEMA) or r.get("risk_level") not in RISK_LEVELS
    ]
    rows_ok = bool(drows) and not bad_rows
    add(
        "Decision Table & Risk Coverage",
        20.0,
        rows_ok,
        f"{len(drows)} valid decision row(s)" if rows_ok else (
            "No decision table rows" if not drows else f"Invalid decision row(s) at positions {bad_rows[:3]}"
        ),
        earned=10.0 if (drows and bad_rows) else 0.0,
    )

    checklist = ch.get("checklist") if isinstance(ch.get("checklist"), list) else []
    chk_ok = bool(checklist) and all(isinstance(x, str) and x.strip() for x in checklist)
    add(
        "Actionable Checklist",
        10.0,
        chk_ok,
        f"{len(checklist)} checklist item(s)" if chk_ok else "Checklist missing or empty",
    )

    hr_ok = ch.get("human_review_required") is True
    add(
        "Human Review Safeguard",
        15.0,
        hr_ok,
        "human_review_required=true" if hr_ok else "human_review_required must be true",
    )

    refs = ch.get("references") if isinstance(ch.get("references"), list) else []
    unknown_refs = [r for r in refs if r not in registry_ids]
    refs_ok = bool(refs) and not unknown_refs
    add(
        "Citation Grounding",
        10.0,
        refs_ok,
        f"{len(refs)} grounded source reference(s)" if refs_ok else (
            "No source references" if not refs else f"Unknown references: {', '.join(unknown_refs[:3])}"
        ),
    )

    total = round(sum(c["score"] for c in criteria), 1)
    max_total = round(sum(c["max_score"] for c in criteria), 1)
    return {
        "chapter_id": ch.get("id", "?"),
        "title": ch.get("title", ch.get("id", "?")),
        "score": total,
        "max_score": max_total,
        "passed": not errs,
        "errors": errs,
        "criteria": criteria,
    }
