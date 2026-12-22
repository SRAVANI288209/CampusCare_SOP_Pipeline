import json
import unittest

from orchestrator.dependency_graph import DependencyGraph
from orchestrator.scenario import validate_scenario
from orchestrator.state_manager import StateManager
from orchestrator.task_scheduler import TaskScheduler
from orchestrator.workflow import WORKFLOW
from schemas.errors import GraphError, InvalidTransition, PipelineError, ScenarioError
from schemas.models import TaskSpec, TaskState

from tests.helpers import make_manager, scenario, tmpdir


class GraphTests(unittest.TestCase):
    def test_workflow_graph_is_valid_and_has_parallel_stage(self):
        g = DependencyGraph()
        for k, _, d in WORKFLOW:
            g.add(k, d)
        g.validate()
        lv = g.levels()
        self.assertEqual(lv["requirements"], lv["research"])
        self.assertGreater(lv["release"], lv["qa"])

    def test_cycle_detected(self):
        g = DependencyGraph()
        g.add("a", ["b"]); g.add("b", ["a"])
        with self.assertRaises(GraphError):
            g.validate()

    def test_unknown_dependency(self):
        g = DependencyGraph()
        g.add("a", ["zzz"])
        with self.assertRaises(GraphError):
            g.validate()

    def test_scheduler_blocks_dependents_of_failures(self):
        g = DependencyGraph()
        g.add("a"); g.add("b", ["a"]); g.add("c")
        done, failed, blocked = TaskScheduler(g, 2).run(lambda n: n != "a")
        self.assertEqual((done, failed, blocked), ({"c"}, {"a"}, {"b"}))


class StateTests(unittest.TestCase):
    def setUp(self):
        self.s = StateManager(":memory:")
        self.spec = TaskSpec("t", "p", "agent", "d")
        self.s.create_run("r", "p", scenario(), "mock", "m", {})
        self.s.register_task("r", self.spec, [])

    def test_legal_path(self):
        for st in (TaskState.ASSIGNED, TaskState.IN_PROGRESS, TaskState.REVIEW, TaskState.APPROVED):
            self.s.transition("r", "t", st)
        self.assertEqual(self.s.get_state("r", "t"), TaskState.APPROVED)

    def test_illegal_transition_rejected(self):
        with self.assertRaises(InvalidTransition):
            self.s.transition("r", "t", TaskState.APPROVED)  # cannot self-approve from PENDING

    def test_unapproved_output_cannot_be_consumed(self):
        with self.assertRaises(PipelineError):
            self.s.get_approved_output("r", "t")

    def test_approved_cannot_be_reset(self):
        for st in (TaskState.ASSIGNED, TaskState.IN_PROGRESS, TaskState.REVIEW, TaskState.APPROVED):
            self.s.transition("r", "t", st)
        with self.assertRaises(InvalidTransition):
            self.s.force_reset("r", "t", "x")


class ScenarioTests(unittest.TestCase):
    def test_rejects_non_synthetic(self):
        s = scenario(); s["synthetic"] = False
        with self.assertRaises(ScenarioError):
            validate_scenario(s)

    def test_rejects_personal_data(self):
        s = scenario(); s["description"] = "contact jane@example.com"
        with self.assertRaises(ScenarioError):
            validate_scenario(s)


class TranscriptTests(unittest.TestCase):
    def test_transcripts_recorded_and_exported(self):
        with tmpdir() as tmp:
            mgr, state = make_manager(tmp)
            mgr.run(scenario(), run_id="r1")
            rows = state.list_transcripts("r1")
            self.assertGreater(len(rows), 10)
            from pathlib import Path
            jl = Path(tmp) / "log" / "r1.jsonl"
            self.assertTrue(jl.exists() and (Path(tmp) / "log" / "r1.md").exists())
            first = json.loads(jl.read_text().splitlines()[0])
            self.assertIn("prompt", first)


if __name__ == "__main__":
    unittest.main()
