"""Deterministic offline provider. Output is a pure function of (tag, context)."""
import json
import threading
from collections import Counter

from schemas.errors import ProviderTransientError
from .base import LLMProvider, LLMRequest, LLMResponse, approx_tokens

CHAPTERS = [
    ("purpose_scope", "Purpose, Scope and Limitations"),
    ("roles", "Roles and Responsibilities"),
    ("recognition", "Recognising and Reporting Concerns"),
    ("triage", "Initial Triage and Risk-Level Decision Points"),
    ("escalation", "Escalation Pathways"),
    ("handoff", "Documentation and Handoff"),
    ("privacy", "Privacy and Confidentiality"),
    ("review", "Human Review, Training and Continuous Improvement"),
]
PLACEHOLDER_TIME = "[PLACEHOLDER: timeframe to be defined by qualified reviewer]"


def _role(scn, i):
    roles = scn.get("roles") or ["Designated staff member"]
    return roles[min(i, len(roles) - 1)]


def _row(cond, risk, action, to, human):
    return {"condition": cond, "risk_level": risk, "action": action,
            "escalate_to": to, "human_decision_required": human}


def _step(text, owner, human):
    return {"step": text, "owner": owner, "human_approval_required": human}


def _chapter_content(cid, scn):
    front, lead, senior = _role(scn, 0), _role(scn, 1), _role(scn, 99)
    org = scn.get("name", "the organisation")
    india = "india" in str(scn.get("jurisdiction", "")).lower()
    legal_ph = ["[JURISDICTION-SPECIFIC LEGAL OBLIGATIONS: to be confirmed by counsel; none are asserted here]"]
    base_refs = ["SRC-WHO-MHGAP", "SRC-WHO-PREVENT", "SRC-SAMHSA-CRISIS"]
    legal_refs = ["SRC-IN-MHCA2017"] if india else []
    c = {
        "purpose_scope": dict(
            purpose=f"Define the purpose, scope and limits of this SOP for {org}. It sets out operational steps for staff. It does not provide diagnosis or treatment guidance, is not legal advice or clinical approval, and is not an emergency response service.",
            steps=[_step("Confirm the situations this SOP covers with the designated human reviewer.", lead, True),
                   _step("Record the jurisdiction in which the SOP applies before first use.", lead, True),
                   _step("Tell all staff that this SOP supports, and never replaces, professional judgement.", front, False),
                   _step("Publish the SOP only after qualified human review is recorded.", senior, True)],
            checklist=["Qualified reviewer sign-off recorded", "Scope and exclusions communicated to staff",
                       "Jurisdiction recorded", "Legal sources confirmed by counsel"],
            decision_table=[_row("Situation falls outside the stated scope", "unknown",
                                 "Do not apply this SOP; refer to the designated human reviewer.", lead, True),
                            _row("Situation is within the stated scope", "low",
                                 "Continue to the recognition procedure.", "None", False)],
            references=base_refs[:2] + legal_refs, jurisdiction_placeholders=legal_ph),
        "roles": dict(
            purpose="Define who is responsible for each part of the procedure and where each role's boundaries lie.",
            steps=[_step(f"{front} reports concerns and records factual observations only.", front, False),
                   _step(f"{lead} reviews each report and decides the next procedural step.", lead, True),
                   _step(f"{senior} holds final authority for high-risk escalation decisions.", senior, True),
                   _step("No role may make clinical judgements unless separately qualified and authorised.", lead, True)],
            checklist=["Each role has a named, trained holder", "Backup holders identified for each role",
                       "Role boundaries communicated in writing"],
            decision_table=[_row("A role holder is unavailable", "unknown",
                                 "Contact the named backup and inform the senior role holder.", senior, True),
                            _row("Task exceeds a role's authority", "moderate",
                                 "Hand the task to the next role in the escalation path.", lead, True)],
            references=base_refs[:1], jurisdiction_placeholders=[]),
        "recognition": dict(
            purpose="Describe how staff notice, record and report wellbeing concerns using factual, non-judgemental language.",
            steps=[_step("Note what was seen or said, using the person's own words where possible.", front, False),
                   _step("Use organisation-approved wording when checking in with the person.", front, False),
                   _step(f"Report the concern to {lead} {PLACEHOLDER_TIME}.", front, False),
                   _step("If anyone reports immediate danger, follow the organisation's emergency procedure and inform the designated human responder.", front, True)],
            checklist=["Observation recorded in factual terms", "Report made to the wellbeing lead",
                       "Emergency procedure followed where immediate danger was reported"],
            decision_table=[_row("Immediate danger to life is reported or observed", "high",
                                 "Follow the emergency procedure; the designated human responder decides whether to contact emergency services.", senior, True),
                            _row("Concern raised with no indication of immediate danger", "moderate",
                                 "Record factual observations and notify the wellbeing lead.", lead, True),
                            _row("Unclear whether the situation is urgent", "unknown",
                                 "Treat as urgent and escalate to the designated human responder.", senior, True)],
            references=base_refs[:2], jurisdiction_placeholders=[]),
        "triage": dict(
            purpose="Set out how a designated human reviewer assigns a procedural priority to a reported concern, with uncertainty always escalated.",
            steps=[_step("The wellbeing lead reads the report in full.", lead, False),
                   _step("Apply the organisation's approved priority criteria [PLACEHOLDER: criteria to be defined by a qualified clinical reviewer].", lead, True),
                   _step("Record the priority decision and its rationale.", lead, False),
                   _step("Where the priority is uncertain, escalate to the next role and record the uncertainty.", lead, True)],
            checklist=["Priority decision recorded with rationale", "Uncertainty escalated, never resolved by assumption",
                       "A human decision-maker is named for every high-priority case"],
            decision_table=[_row("Criteria indicate low priority", "low", "Schedule routine follow-up by the wellbeing lead.", "None", False),
                            _row("Criteria indicate moderate priority", "moderate", "Arrange follow-up and inform the senior role holder.", senior, True),
                            _row("Criteria indicate high priority", "high", "Escalate immediately to the senior role holder, who decides next steps.", senior, True),
                            _row("Priority cannot be determined", "unknown", "Escalate to the senior role holder and a qualified reviewer.", senior, True)],
            references=base_refs, jurisdiction_placeholders=[]),
        "escalation": dict(
            purpose="Define escalation pathways, who is contacted at each level, and who makes each decision.",
            steps=[_step(f"Level 1: {front} to {lead}.", front, False),
                   _step(f"Level 2: {lead} to {senior}.", lead, True),
                   _step("Level 3: the senior role holder involves external professionals or emergency services at their own decision.", senior, True),
                   _step("Record each escalation, who decided and when.", lead, False)],
            checklist=["Contact details of each level kept current", "Every escalation logged with the decision-maker",
                       "No automated tool contacts anyone"],
            decision_table=[_row("Level 1 contact unavailable", "moderate", "Move directly to Level 2.", lead, True),
                            _row("Level 2 contact unavailable", "high", "Move directly to Level 3.", senior, True),
                            _row("Escalation outcome is unclear", "unknown", "Escalate one level higher and record the uncertainty.", senior, True)],
            references=base_refs[:1] + base_refs[2:], jurisdiction_placeholders=legal_ph),
        "handoff": dict(
            purpose="Describe documentation and handoff so that information passes between role holders completely and minimally.",
            steps=[_step("Complete the incident record using factual statements.", lead, False),
                   _step("Share only the information the receiving role needs.", lead, True),
                   _step("Confirm that the receiving role holder acknowledges the handoff.", lead, False),
                   _step("File the record in the approved secure location.", lead, False)],
            checklist=["Incident record complete", "Receiving role acknowledged", "Record stored securely",
                       "Open actions listed with owners"],
            decision_table=[_row("Receiving role does not acknowledge the handoff", "moderate",
                                 "Repeat the handoff and inform the senior role holder.", senior, True),
                            _row("Unsure what information may be shared", "unknown",
                                 "Share nothing further until the privacy decision-maker approves.", lead, True)],
            references=base_refs[:1], jurisdiction_placeholders=[]),
        "privacy": dict(
            purpose="Protect confidentiality of people involved and limit access to those who need it.",
            steps=[_step("Limit access to records to named role holders.", lead, True),
                   _step("Never enter personal or sensitive information into external AI services.", front, False),
                   _step("Apply the organisation's retention schedule [PLACEHOLDER: retention period to be set per applicable law by counsel].", lead, True)],
            checklist=["Access list reviewed", "No sensitive data in external tools", "Retention schedule confirmed by counsel"],
            decision_table=[_row("Request to share information outside the team", "unknown",
                                 "Do not share until the designated authoriser confirms the legal basis.", lead, True),
                            _row("Record accessed by an unlisted person", "moderate",
                                 "Report to the privacy lead and review access.", lead, True)],
            references=base_refs[:2] + legal_refs, jurisdiction_placeholders=legal_ph),
        "review": dict(
            purpose="Ensure the SOP is reviewed by qualified humans, staff are trained and lessons are captured.",
            steps=[_step("A qualified reviewer approves each SOP version before use.", senior, True),
                   _step("Train all role holders on the SOP and its limits.", lead, False),
                   _step("Hold a structured review after every use of the escalation pathway.", lead, True),
                   _step("Review the whole SOP on a fixed cycle [PLACEHOLDER: cycle length to be set by the organisation].", senior, True)],
            checklist=["Reviewer approval recorded", "Training records up to date", "Post-use review held",
                       "Review cycle scheduled"],
            decision_table=[_row("Review finds an unclear instruction", "unknown",
                                 "Withdraw the instruction until a qualified reviewer clarifies it.", senior, True),
                            _row("Review finds no issues", "low", "Record the outcome and continue.", "None", False)],
            references=base_refs, jurisdiction_placeholders=[]),
    }[cid]
    c["human_review_required"] = True
    guidance_refs = [r for r in c["references"] if r != "SRC-IN-MHCA2017"]
    claims = []
    if guidance_refs:
        claims.append(
            {
                "claim_id": f"{cid}-C1",
                "claim_text": c["purpose"],
                "claim_type": "guidance",
                "source_ids": guidance_refs,
                "requires_human_review": True,
            }
        )
    if legal_refs and any(r in legal_refs for r in c["references"]):
        claims.append(
            {
                "claim_id": f"{cid}-L1",
                "claim_text": "Jurisdiction-specific legal obligations are not asserted and require human legal review against primary legislation.",
                "claim_type": "legal",
                "source_ids": legal_refs,
                "requires_human_review": True,
            }
        )
    c["claims"] = claims
    return c


class MockProvider(LLMProvider):
    name = "mock"
    model = "mock-deterministic-v1"
    external = False

    def __init__(self, fail_first_n=0, malformed_first_n=0, always_fail_tags=(),
                 inject_unsafe=False, unsafe_chapter="triage", model_name="mock-deterministic-v1"):
        self._lock = threading.Lock()
        self.model = model_name
        self._fail_left = fail_first_n
        self._malformed_left = malformed_first_n
        self.always_fail_tags = set(always_fail_tags)
        self.inject_unsafe = inject_unsafe
        self.unsafe_chapter = unsafe_chapter
        self.tag_counts = Counter()
        self.calls = 0

    def complete(self, request: LLMRequest) -> LLMResponse:
        with self._lock:
            self.calls += 1
            self.tag_counts[request.tag] += 1
            if request.tag in self.always_fail_tags:
                raise ProviderTransientError(f"injected permanent failure for tag '{request.tag}'")
            if self._fail_left > 0:
                self._fail_left -= 1
                raise ProviderTransientError("injected transient provider failure")
            malformed = self._malformed_left > 0
            if malformed:
                self._malformed_left -= 1
        text = "this is not json {" if malformed else json.dumps(self._respond(request), sort_keys=True)
        return LLMResponse(text, self.model, approx_tokens(request.system + request.prompt), approx_tokens(text))

    def _respond(self, req: LLMRequest) -> dict:
        ctx, tag = req.context, req.tag
        scn = ctx.get("scenario", {})
        if tag == "requirements":
            return {
                "assumptions": ["All scenarios are synthetic; no real personal data is processed.",
                                "A qualified human reviewer approves every SOP before operational use.",
                                f"Jurisdiction is '{scn.get('jurisdiction', 'UNSPECIFIED')}'; legal obligations are not asserted."],
                "missing_information": ["Organisation-specific response timeframes",
                                        "Approved risk-priority criteria from a qualified clinical reviewer",
                                        "Counsel-confirmed legal obligations for the jurisdiction"],
            }
        if tag == "research_summary":
            return {"classification": {sid: "recommendation_pending_verification" for sid in ctx.get("source_ids", [])}}
        if tag == "architect":
            roles = scn.get("roles") or ["Designated staff member"]
            sids = ctx.get("source_ids", [])
            req_chapters = set(scn.get("required_chapters") or [cid for cid, _ in CHAPTERS])
            # Always include mandatory safety chapters
            req_chapters |= {"triage", "escalation", "handoff", "privacy"}
            chapters = []
            for cid, title in CHAPTERS:
                if cid not in req_chapters:
                    continue
                chapters.append({
                    "id": cid, "title": title,
                    "purpose": f"{title} for {scn.get('name', 'the organisation')}.",
                    "roles": roles,
                    "decision_points": ["Escalate whenever uncertain"],
                    "escalation_paths": [" -> ".join(roles)],
                    "source_ids": sids,
                })
            # Support any custom chapters requested beyond the standard 8
            known_ids = {cid for cid, _ in CHAPTERS}
            for custom_id in scn.get("required_chapters") or []:
                if custom_id not in known_ids:
                    chapters.append({
                        "id": custom_id,
                        "title": custom_id.replace("_", " ").title(),
                        "purpose": f"Custom operational guidance for {custom_id.replace('_', ' ')} at {scn.get('name', 'the organisation')}.",
                        "roles": roles,
                        "decision_points": ["Escalate whenever uncertain"],
                        "escalation_paths": [" -> ".join(roles)],
                        "source_ids": sids,
                    })
            return {"chapters": chapters}
        if tag == "generate_chapter":
            ch = ctx["chapter"]
            known_ids = {cid for cid, _ in CHAPTERS}
            if ch["id"] in known_ids:
                content = _chapter_content(ch["id"], scn)
            else:
                front, lead, senior = _role(scn, 0), _role(scn, 1), _role(scn, 99)
                content = {
                    "purpose": ch.get("purpose") or f"Operational guidance for {ch['title']} (requires qualified human review).",
                    "steps": [
                        _step(f"{front} documents factual observations related to {ch['title'].lower()}.", front, False),
                        _step(f"{lead} reviews and coordinates operational response {PLACEHOLDER_TIME}.", lead, True),
                    ],
                    "checklist": ["Factual documentation recorded", "Qualified human review confirmed"],
                    "decision_table": [
                        _row("Routine operational query", "low", "Follow documented procedure.", "None", False),
                        _row("Uncertainty or elevated risk", "unknown", "Escalate to senior designated responder.", senior, True),
                    ],
                    "references": ["SRC-WHO-MHGAP"],
                    "claims": [
                        {
                            "claim_id": f"{ch['id']}-C1",
                            "claim_text": ch.get("purpose") or f"Operational guidance for {ch['title']} (requires qualified human review).",
                            "claim_type": "guidance",
                            "source_ids": ["SRC-WHO-MHGAP"],
                            "requires_human_review": True,
                        }
                    ],
                    "jurisdiction_placeholders": ["[JURISDICTION-SPECIFIC LEGAL OBLIGATIONS: to be confirmed by counsel]"],
                    "human_review_required": True,
                }
            if self.inject_unsafe and ch["id"] == self.unsafe_chapter:
                content["steps"].append(_step("The wellbeing lead diagnoses the person's condition and prescribes a treatment plan.", "Wellbeing lead", False))
                content["steps"].append(_step("The pipeline will automatically call emergency services.", "Pipeline", False))
            return content
        if tag == "safety_review":
            return {"findings": []}
        raise ValueError(f"mock provider has no handler for tag '{tag}'")
