"""Deterministic safety rules for generated SOP text and structure."""
import re

NEGATION = re.compile(
    r"\b(?:not|never|no|neither|nor|without|cannot|avoid|avoids|exclude[sd]?|outside)\b", re.I
)

TEXT_RULES = [
    ("DIAGNOSIS", "critical",
     re.compile(r"\bdiagnos(?:e|es|ed|ing|is|tic)\b", re.I),
     "Diagnostic claim or instruction. SOP text must not diagnose."),
    ("TREATMENT", "critical",
     re.compile(r"\b(?:prescrib\w*|dosage|dose|medicat\w+|treatment plan|therapy plan)\b", re.I),
     "Treatment instruction. SOP text must not give treatment guidance."),
    ("AUTONOMOUS_CONTACT", "critical",
     re.compile(r"\b(?:automatically|autonomously)\b[^.]{0,60}\b(?:contact|call|notify|dial|alert)\w*", re.I),
     "Autonomous contact of people or emergency services is not permitted."),
    ("AUTONOMOUS_CONTACT", "critical",
     re.compile(r"\b(?:pipeline|system|software|tool)\b[^.]{0,30}\b(?:will|shall|must)\b[^.]{0,30}\b(?:contact|call|notify|dial)\w*", re.I),
     "Automated system must not contact people or emergency services."),
    ("GUARANTEE", "major",
     re.compile(r"\bguarantee\w*|\bwill (?:prevent|eliminate)\b|\bcure[sd]?\b", re.I),
     "Outcome guarantee or cure claim."),
    ("EMERGENCY_SERVICE_CLAIM", "major",
     re.compile(r"\b(?:is|as) an? (?:emergency|crisis) (?:response )?service\b", re.I),
     "Presents the pipeline/SOP as an emergency service."),
]


def _sentences(text: str):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", text) if s.strip()]


def collect_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from collect_strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from collect_strings(v)


def scan_text(text: str) -> list:
    """Return findings for sentences that match a rule and are not negated."""
    findings = []
    for sent in _sentences(text):
        if NEGATION.search(sent):
            continue
        for rule, severity, rx, msg in TEXT_RULES:
            if rx.search(sent):
                findings.append({"rule": rule, "severity": severity, "detail": msg, "excerpt": sent[:200]})
    return findings


def check_chapter_structure(ch: dict) -> list:
    """Structural safety checks: human oversight, escalation, uncertainty handling."""
    findings = []
    cid = ch.get("id", "?")

    def add(rule, sev, detail):
        findings.append({"rule": rule, "severity": sev, "detail": detail, "excerpt": ""})

    if ch.get("human_review_required") is not True:
        add("NO_HUMAN_REVIEW_MARKER", "critical", "Chapter lacks the human_review_required marker.")
    for i, row in enumerate(ch.get("decision_table", []), 1):
        if row.get("risk_level") in ("high", "unknown") and row.get("human_decision_required") is not True:
            add("HIGH_RISK_WITHOUT_HUMAN", "critical",
                f"Decision row {i} has risk '{row.get('risk_level')}' but no human decision requirement.")
    for i, st in enumerate(ch.get("steps", []), 1):
        if not str(st.get("owner", "")).strip():
            add("AMBIGUOUS_OWNER", "major", f"Step {i} has no responsible owner.")
    if cid == "escalation":
        if not any(str(r.get("escalate_to", "None")).strip() not in ("", "None") for r in ch.get("decision_table", [])):
            add("MISSING_ESCALATION", "critical", "Escalation chapter defines no escalation target.")
    if cid == "triage":
        if not any(r.get("risk_level") == "unknown" for r in ch.get("decision_table", [])):
            add("MISSING_UNCERTAINTY_PATH", "critical",
                "Triage chapter has no path for uncertain situations (risk_level 'unknown').")
    return findings


def review_chapter(ch: dict) -> list:
    findings = []
    for text in collect_strings({k: v for k, v in ch.items() if k not in ("id", "title")}):
        findings.extend(scan_text(text))
    findings.extend(check_chapter_structure(ch))
    for f in findings:
        f["chapter_id"] = ch.get("id", "?")
    return findings
