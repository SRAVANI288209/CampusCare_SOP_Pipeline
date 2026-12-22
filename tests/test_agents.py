import unittest
from pathlib import Path

from agents import AGENT_CLASSES
from agents.release_agent import ReleaseAgent
from agents.research_agent import ResearchAgent
from agents.requirements_agent import RequirementsAgent
from config import load_config
from providers import MockProvider
from schemas.models import TaskSpec

from tests.helpers import scenario, tmpdir


def spec(ctx):
    return TaskSpec("t", "p", "a", "d", input_context=ctx)


class AgentTests(unittest.TestCase):
    def test_nine_agents_with_distinct_ids_roles_and_schemas(self):
        self.assertEqual(len(AGENT_CLASSES), 9)
        roles = {c.role for c in AGENT_CLASSES.values()}
        self.assertEqual(len(roles), 9)
        for c in AGENT_CLASSES.values():
            self.assertTrue(c.output_schema and c.responsibilities)

    def test_requirements_agent_writes_traceability(self):
        with tmpdir() as tmp:
            r = RequirementsAgent(MockProvider(), Path(tmp), load_config()).run(spec({"scenario": scenario()}))
            self.assertEqual(r.status, "success")
            self.assertEqual(len(r.structured_output["acceptance_criteria"]), 14)
            self.assertTrue((Path(tmp) / "requirements_traceability.md").exists())

    def test_research_agent_flags_unverified_and_never_invents(self):
        with tmpdir() as tmp:
            r = ResearchAgent(MockProvider(), Path(tmp), load_config()).run(spec({}))
            out = r.structured_output
            self.assertEqual(out["verified_count"], 0)
            self.assertTrue(any("UNVERIFIED" in f["flag"] for f in out["flags"]))
            self.assertTrue(all(s["provision"].startswith("TO_BE_CONFIRMED") for s in out["sources"]))

    def test_malformed_llm_output_becomes_retryable_error(self):
        with tmpdir() as tmp:
            r = RequirementsAgent(MockProvider(malformed_first_n=1), Path(tmp), load_config()).run(spec({"scenario": scenario()}))
            self.assertEqual(r.status, "error")
            self.assertTrue(r.execution_metadata["retryable"])
            self.assertIn("MalformedOutputError", r.errors[0])

    def test_release_blocked_on_critical_safety(self):
        with tmpdir() as tmp:
            deps = {"requirements": {"acceptance_criteria": [1]},
                    "safety": {"critical_count": 1, "major_count": 0},
                    "validation": {"passed": True, "unverified_sources": []},
                    "generation": {"chapters": [{"human_review_required": True}]},
                    "qa": {"status": "passed", "tests_run": 5, "summary": "OK"}}
            r = ReleaseAgent(MockProvider(), Path(tmp), load_config()).run(
                spec({"scenario": scenario(), "dependency_outputs": deps}))
            self.assertEqual(r.status, "error")
            self.assertFalse(r.execution_metadata["retryable"])
            self.assertIn("Release blocked", r.errors[0])

    def test_release_blocked_when_tests_failed(self):
        with tmpdir() as tmp:
            deps = {"requirements": {"acceptance_criteria": [1]},
                    "safety": {"critical_count": 0, "major_count": 0},
                    "validation": {"passed": True, "unverified_sources": []},
                    "generation": {"chapters": [{"human_review_required": True}]},
                    "qa": {"status": "failed", "tests_run": 5, "summary": "FAILED"}}
            r = ReleaseAgent(MockProvider(), Path(tmp), load_config()).run(
                spec({"scenario": scenario(), "dependency_outputs": deps}))
            self.assertEqual(r.status, "error")

    def test_architect_generation_safety_validation_qa_documentation_agents(self):
        from agents.sop_architect import SOPArchitectAgent
        from agents.generation_agent import GenerationAgent
        from agents.safety_agent import SafetyAgent
        from agents.validation_agent import ValidationAgent
        from agents.qa_agent import QAAgent
        from agents.documentation_agent import DocumentationAgent

        with tmpdir() as tmp:
            out = Path(tmp)
            cfg = load_config(overrides={"qa": {"run_tests": False}})
            scn = scenario()
            res = ResearchAgent(MockProvider(), out, cfg).run(spec({"scenario": scn})).structured_output
            arch = SOPArchitectAgent(MockProvider(), out, cfg).run(
                spec({"scenario": scn, "dependency_outputs": {"research": res}})).structured_output
            self.assertEqual(len(arch["chapters"]), 8)

            gen = GenerationAgent(MockProvider(), out, cfg).run(
                spec({"scenario": scn, "dependency_outputs": {"research": res, "architect": arch}})).structured_output
            self.assertEqual(len(gen["chapters"]), 8)

            saf = SafetyAgent(MockProvider(), out, cfg).run(
                spec({"scenario": scn, "dependency_outputs": {"generation": gen}})).structured_output
            self.assertTrue(saf["passed"])

            val = ValidationAgent(MockProvider(), out, cfg).run(
                spec({"scenario": scn, "structured_outputs": {}, "dependency_outputs": {
                    "generation": gen, "architect": arch, "research": res, "safety": saf}})).structured_output
            self.assertTrue(val["passed"])
            self.assertEqual(val["validation_score"], 100.0)

            qa = QAAgent(MockProvider(), out, cfg).run(
                spec({"scenario": scn, "dependency_outputs": {"validation": val}})).structured_output
            self.assertEqual(qa["status"], "skipped")

            doc = DocumentationAgent(MockProvider(), out, cfg).run(
                spec({"scenario": scn, "structured_dir": str(out / "structured"),
                      "dependency_outputs": {"generation": gen, "research": res, "validation": val}})).structured_output
            self.assertIn("SOP.md", doc["files"])
            self.assertTrue((out / "structured" / "sop" / "final_sop.pdf").exists())


if __name__ == "__main__":
    unittest.main()
