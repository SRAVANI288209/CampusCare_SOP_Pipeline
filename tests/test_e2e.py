import hashlib
import json
import unittest
from pathlib import Path

from config import ROOT

from tests.helpers import make_manager, scenario, tmpdir

DELIVERABLES = ["SOP.md", "requirements_traceability.md", "agent_reference.md", "release_report.md",
                "execution_report.json", "execution_report.md", "execution.log"]


class E2ETests(unittest.TestCase):
    def test_all_synthetic_scenarios_complete(self):
        for f in sorted((ROOT / "data" / "scenarios").glob("*.json")):
            with tmpdir() as tmp:
                mgr, _ = make_manager(tmp)
                rep = mgr.run(scenario(f.name), run_id="e2e")
                self.assertEqual(rep.status, "COMPLETED", f.name)
                self.assertTrue(all(t["state"] == "APPROVED" for t in rep.tasks))
                for d in DELIVERABLES:
                    self.assertTrue((Path(tmp) / "out" / "e2e" / d).exists(), d)
                self.assertEqual(len(list((Path(tmp) / "out" / "e2e" / "chapters").glob("*.md"))), 8)

    def test_mock_mode_needs_no_credentials_or_network(self):
        import os
        for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
            os.environ.pop(k, None)
        with tmpdir() as tmp:
            mgr, _ = make_manager(tmp)
            self.assertEqual(mgr.run(scenario(), run_id="x").status, "COMPLETED")

    def test_deterministic_output(self):
        hashes = []
        for _ in range(2):
            with tmpdir() as tmp:
                mgr, _ = make_manager(tmp)
                mgr.run(scenario(), run_id="d")
                sop = (Path(tmp) / "out" / "d" / "SOP.md").read_bytes()
                tr = (Path(tmp) / "out" / "d" / "requirements_traceability.md").read_bytes()
                hashes.append(hashlib.sha256(sop + tr).hexdigest())
        self.assertEqual(hashes[0], hashes[1])

    def test_sop_content_guarantees(self):
        with tmpdir() as tmp:
            mgr, _ = make_manager(tmp)
            mgr.run(scenario("s3_helpline.json"), run_id="g")
            sop = (Path(tmp) / "out" / "g" / "SOP.md").read_text()
            self.assertIn("REQUIRES QUALIFIED HUMAN REVIEW", sop)
            self.assertIn("not an emergency response service", sop)
            self.assertIn("to be confirmed by counsel", sop)
            self.assertIn("unverified", sop)
            # India scenario cites the legal source in chapters (flagged unverified); others do not.
            self.assertTrue(any("SRC-IN-MHCA2017" in l for l in self._cited(sop)))
            self.assertFalse(any("SRC-IN-MHCA2017" in l for l in self._cited(self._sop(scenario("s1_university.json")))))

    @staticmethod
    def _cited(sop):
        return [l for l in sop.splitlines() if l.startswith("**Sources:**")]

    def _sop(self, scn):
        with tmpdir() as tmp:
            mgr, _ = make_manager(tmp)
            mgr.run(scn, run_id="z")
            return (Path(tmp) / "out" / "z" / "SOP.md").read_text()

    def test_unsafe_generated_content_stops_pipeline_before_release(self):
        from providers import MockProvider
        with tmpdir() as tmp:
            mgr, state = make_manager(tmp, MockProvider(inject_unsafe=True))
            rep = mgr.run(scenario(), run_id="u")
            by = {t["task_id"]: t for t in rep.tasks}
            self.assertEqual(rep.status, "FAILED")
            self.assertEqual(by["safety"]["state"], "APPROVED")  # safety reports; it does not self-fix
            self.assertEqual(by["validation"]["state"], "FAILED")
            self.assertEqual(by["release"]["state"], "PENDING")
            self.assertEqual(by["validation"]["attempts"], 1)  # non-retryable
            self.assertTrue(state.list_escalations("u"))
            self.assertFalse((Path(tmp) / "out" / "u" / "SOP.md").exists())


if __name__ == "__main__":
    unittest.main()
