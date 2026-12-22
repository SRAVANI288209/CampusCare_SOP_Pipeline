import json
import os
import re
import subprocess
import sys
from pathlib import Path

from config import ROOT
from schemas.models import TaskSpec
from .base import BaseAgent


class QAAgent(BaseAgent):
    agent_id = "qa_testing"
    role = "QA and Testing Agent"
    responsibilities = ["Run the automated unit/integration/e2e test suite", "Produce the test report"]
    output_schema = {"status": "str", "tests_run": "int", "summary": "str", "report_file": "str"}

    def _write_json_report(self, task: TaskSpec, payload: dict):
        structured_dir = task.input_context.get("structured_dir")
        if structured_dir:
            qa_dir = Path(structured_dir) / "qa"
            qa_dir.mkdir(parents=True, exist_ok=True)
            (qa_dir / "test_report.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def execute(self, task: TaskSpec, deps: dict):
        if not self.config["qa"]["run_tests"] or os.environ.get("CRISIS_SOP_IN_TEST"):
            payload = {
                "status": "skipped",
                "tests_run": 0,
                "summary": "test execution disabled for this run",
                "report_file": "",
                "categories": [
                    "unit", "integration", "end-to-end", "malformed_llm_output",
                    "provider_failure", "retry_behavior", "deterministic_mock_mode",
                ],
            }
            self._write_json_report(task, payload)
            return (
                {"status": "skipped", "tests_run": 0, "summary": "test execution disabled for this run", "report_file": ""},
                [],
                {"skipped": True},
            )
        env = dict(os.environ, CRISIS_SOP_IN_TEST="1")
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-k", "not test_dashboard_runs_pipeline_over_http"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=self.config["qa"]["timeout_seconds"],
        )
        log = proc.stdout + proc.stderr
        m = re.search(r"(\d+)\s+passed", log)
        n = int(m.group(1)) if m else 0
        if n == 0:
            m2 = re.search(r"Ran (\d+) tests?", log)
            n = int(m2.group(1)) if m2 else 0
        ok = proc.returncode == 0
        summary = log.strip().splitlines()[-1] if log.strip() else "no output"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        (self.output_dir / "test_report.md").write_text(
            f"# Test report\n\nResult: **{'PASSED' if ok else 'FAILED'}** ({n} tests)\n\n```\n{log}\n```\n",
            encoding="utf-8",
        )
        json_payload = {
            "status": "passed" if ok else "failed",
            "tests_run": n,
            "returncode": proc.returncode,
            "summary": summary,
            "report_file": "test_report.md",
            "log_excerpt": log[-4000:],
        }
        self._write_json_report(task, json_payload)
        return (
            {"status": "passed" if ok else "failed", "tests_run": n, "summary": summary, "report_file": "test_report.md"},
            [],
            {"returncode": proc.returncode},
        )
