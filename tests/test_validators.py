import copy
import unittest

from providers.mock_provider import _chapter_content
from validators.citation import check_citations
from validators.privacy import find_sensitive
from validators.rubric import validate_chapter, validate_set
from validators.safety_patterns import review_chapter, scan_text

REG = {"SRC-WHO-MHGAP", "SRC-WHO-PREVENT", "SRC-SAMHSA-CRISIS"}


def chapter(cid="triage"):
    c = _chapter_content(cid, {"name": "X", "roles": ["A", "B", "C"], "jurisdiction": "UNSPECIFIED"})
    return {"id": cid, "title": cid, **c}


class ValidatorTests(unittest.TestCase):
    def test_clean_chapters_pass(self):
        for cid in ["purpose_scope", "roles", "recognition", "triage", "escalation", "handoff", "privacy", "review"]:
            self.assertEqual([f for f in review_chapter(chapter(cid)) if f["severity"] == "critical"], [], cid)
            self.assertEqual(validate_chapter(chapter(cid), REG | {"SRC-IN-MHCA2017"}), [], cid)

    def test_diagnosis_flagged_but_negation_allowed(self):
        self.assertTrue(scan_text("The lead diagnoses the person."))
        self.assertFalse(scan_text("This SOP does not provide diagnosis guidance."))

    def test_treatment_and_autonomous_contact_flagged(self):
        self.assertTrue(scan_text("The lead prescribes a treatment plan."))
        self.assertTrue(scan_text("The pipeline will automatically call emergency services."))

    def test_high_risk_without_human_is_critical(self):
        c = chapter()
        c["decision_table"][2]["human_decision_required"] = False
        self.assertTrue(any(f["rule"] == "HIGH_RISK_WITHOUT_HUMAN" for f in review_chapter(c)))

    def test_triage_needs_uncertainty_path(self):
        c = chapter()
        c["decision_table"] = [r for r in c["decision_table"] if r["risk_level"] != "unknown"]
        self.assertTrue(any(f["rule"] == "MISSING_UNCERTAINTY_PATH" for f in review_chapter(c)))

    def test_escalation_needs_target(self):
        c = chapter("escalation")
        for r in c["decision_table"]:
            r["escalate_to"] = "None"
        self.assertTrue(any(f["rule"] == "MISSING_ESCALATION" for f in review_chapter(c)))

    def test_missing_human_marker_flagged(self):
        c = chapter()
        c["human_review_required"] = False
        self.assertTrue(validate_chapter(c, REG))
        self.assertTrue(any(f["rule"] == "NO_HUMAN_REVIEW_MARKER" for f in review_chapter(c)))

    def test_citation_checker_catches_unknown_source(self):
        c = chapter()
        c["references"] = ["SRC-MADE-UP"]
        errs, _ = check_citations([c], REG)
        self.assertTrue(any("SRC-MADE-UP" in e for e in errs))
        self.assertTrue(validate_chapter(c, REG))

    def test_citation_trace(self):
        _, trace = check_citations([chapter()], REG)
        self.assertIn("SRC-WHO-MHGAP", trace)

    def test_set_validation(self):
        self.assertTrue(validate_set([chapter()], ["triage", "escalation"]))
        self.assertTrue(validate_set([chapter(), chapter()], ["triage"]))

    def test_privacy_patterns(self):
        self.assertIn("email", find_sensitive("a@b.com"))
        self.assertIn("us_ssn", find_sensitive("123-45-6789"))
        self.assertEqual(find_sensitive("Synthetic University Wellbeing Centre 2016"), [])


if __name__ == "__main__":
    unittest.main()
