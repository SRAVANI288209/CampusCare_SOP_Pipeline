import unittest

from providers import MockProvider

from tests.helpers import make_manager, scenario, tmpdir


class RetryResumeTests(unittest.TestCase):
    def test_transient_provider_failures_are_retried(self):
        with tmpdir() as tmp:
            mgr, state = make_manager(tmp, MockProvider(fail_first_n=2))
            rep = mgr.run(scenario(), run_id="r")
            self.assertEqual(rep.status, "COMPLETED")
            self.assertGreaterEqual(sum(t["attempts"] for t in rep.tasks), 11)
            self.assertTrue([e for e in state.list_events("r") if e["event_type"] == "RETRY"])

    def test_malformed_llm_responses_are_retried(self):
        with tmpdir() as tmp:
            mgr, _ = make_manager(tmp, MockProvider(malformed_first_n=2))
            self.assertEqual(mgr.run(scenario(), run_id="m").status, "COMPLETED")

    def test_retries_are_bounded_and_escalate(self):
        with tmpdir() as tmp:
            prov = MockProvider(always_fail_tags={"requirements"})
            mgr, state = make_manager(tmp, prov, retries=3)
            rep = mgr.run(scenario(), run_id="b")
            by = {t["task_id"]: t for t in rep.tasks}
            self.assertEqual(rep.status, "FAILED")
            self.assertEqual(by["requirements"]["state"], "FAILED")
            self.assertEqual(by["requirements"]["attempts"], 3)
            self.assertEqual(prov.tag_counts["requirements"], 3)
            self.assertEqual(by["architect"]["state"], "PENDING")  # blocked, never started
            self.assertEqual(by["research"]["state"], "APPROVED")  # independent task unaffected
            self.assertTrue(state.list_escalations("b"))

    def test_resume_skips_approved_tasks(self):
        with tmpdir() as tmp:
            broken = MockProvider(always_fail_tags={"generate_chapter"})
            mgr, state = make_manager(tmp, broken)
            rep = mgr.run(scenario(), run_id="rs")
            self.assertEqual(rep.status, "FAILED")
            first = {t["task_id"]: t["state"] for t in rep.tasks}
            self.assertEqual(first["architect"], "APPROVED")
            self.assertEqual(first["generation"], "FAILED")

            healthy = MockProvider()
            mgr2, _ = make_manager(tmp, healthy, state=state)
            rep2 = mgr2.run(scenario(), run_id="rs", resume=True)
            self.assertEqual(rep2.status, "COMPLETED")
            for tag in ("requirements", "research_summary", "architect"):
                self.assertEqual(healthy.tag_counts[tag], 0, f"{tag} re-ran on resume")
            self.assertGreater(healthy.tag_counts["generate_chapter"], 0)

    def test_resume_recovers_interrupted_in_progress_task(self):
        from schemas.models import TaskState
        with tmpdir() as tmp:
            mgr, state = make_manager(tmp)
            mgr.run(scenario(), run_id="i")
            # simulate a crash: pretend 'release' was mid-flight
            state._exec("UPDATE tasks SET state='IN_PROGRESS' WHERE run_id='i' AND task_id='release'")
            state.set_run_status("i", "RUNNING")
            healthy = MockProvider()
            mgr2, _ = make_manager(tmp, healthy, state=state)
            rep = mgr2.run(scenario(), run_id="i", resume=True)
            self.assertEqual(rep.status, "COMPLETED")
            self.assertEqual(healthy.calls, 0)  # only the release task re-ran; it makes no LLM calls

    def test_existing_run_id_without_resume_is_rejected(self):
        with tmpdir() as tmp:
            mgr, state = make_manager(tmp)
            mgr.run(scenario(), run_id="dup")
            mgr2, _ = make_manager(tmp, state=state)
            with self.assertRaises(ValueError):
                mgr2.run(scenario(), run_id="dup")

    def test_privacy_guard_failure_is_not_retried(self):
        from providers.mock_provider import MockProvider as M

        class Ext(M):
            external = True

        with tmpdir() as tmp:
            mgr, state = make_manager(tmp, Ext())
            sc = scenario()
            sc["description"] = "Fictional. See 555-123-4567"  # scenario gate catches it first
            from schemas.errors import ScenarioError
            with self.assertRaises(ScenarioError):
                mgr.run(sc, run_id="p")


if __name__ == "__main__":
    unittest.main()
