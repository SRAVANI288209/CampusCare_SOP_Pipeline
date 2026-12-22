"""Agent Manager: the central orchestrator. Delegates, validates, retries, escalates, persists, reports."""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path

from agents import AGENT_CLASSES
from config import resolve_path
from generators.renderer import export_sop_bundle
from providers.base import LLMProvider, LLMRequest, LLMResponse
from providers.guard import GuardedProvider
from schemas.models import RetryPolicy, TaskSpec, TaskState
from schemas.validation import validate_against
from .dependency_graph import DependencyGraph
from .observability import get_run_logger, close_logger
from .scenario import validate_scenario
from .state_manager import StateManager
from .task_scheduler import TaskScheduler
from .workflow import WORKFLOW, DESCRIPTIONS

PRE_HUMAN_REVIEW_TASKS = {"requirements", "research", "architect", "generation", "safety", "validation"}


class RecordingProvider(LLMProvider):
    """Wraps a provider: logs every call to the transcript table and tallies usage per task attempt."""

    def __init__(self, inner, state, run_id, task_id, agent_id):
        self.inner, self.state, self.run_id, self.task_id, self.agent_id = inner, state, run_id, task_id, agent_id
        self._u = {"prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0}
        self._lock = threading.Lock()

    name = property(lambda self: self.inner.name)
    model = property(lambda self: self.inner.model)
    external = property(lambda self: self.inner.external)

    def complete(self, request: LLMRequest) -> LLMResponse:
        try:
            resp = self.inner.complete(request)
        except Exception as e:
            self.state.add_transcript(
                self.run_id, self.task_id, self.agent_id, request, "", self.name, self.model,
                0, 0, 0.0, error=f"{type(e).__name__}: {e}",
            )
            raise
        cost = self.inner.estimate_cost(resp)
        with self._lock:
            self._u["prompt_tokens"] += resp.prompt_tokens
            self._u["completion_tokens"] += resp.completion_tokens
            self._u["cost"] += cost
        self.state.add_transcript(
            self.run_id, self.task_id, self.agent_id, request, resp.text, self.name,
            resp.model, resp.prompt_tokens, resp.completion_tokens, cost,
        )
        return resp

    def estimate_cost(self, resp):
        return self.inner.estimate_cost(resp)

    def usage(self):
        with self._lock:
            return dict(self._u)


@dataclass
class RunReport:
    run_id: str
    status: str
    provider: str
    model: str
    tasks: list = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    escalations: list = field(default_factory=list)

    def to_dict(self):
        return self.__dict__

    def to_text(self) -> str:
        t = self.totals
        approved = sum(1 for x in self.tasks if x["state"] == "APPROVED")
        n = len(self.tasks)
        lines = [
            f"Run: {self.run_id}   Status: {self.status}   Provider: {self.provider} ({self.model})",
            f"Progress: {approved}/{n} tasks approved ({100 * approved // max(n, 1)}%)   "
            f"Duration: {t['duration_s']:.2f}s   Tokens: prompt={t['prompt_tokens']} completion={t['completion_tokens']}   "
            f"Est. cost: ${t['cost']:.4f}",
            "",
            f"{'Stage':<6}{'Task':<15}{'Agent':<22}{'State':<12}{'Tries':<6}{'Tokens':<8}{'Secs':<7}Depends on",
            "-" * 95,
        ]
        for x in self.tasks:
            lines.append(
                f"{x['stage']:<6}{x['task_id']:<15}{x['agent_id']:<22}{x['state']:<12}{x['attempts']:<6}"
                f"{x['tokens']:<8}{x['duration_s']:<7.2f}{', '.join(x['depends_on']) or '-'}"
            )
        for x in self.tasks:
            if x["errors"]:
                lines.append(f"  ! {x['task_id']}: {x['errors'][-1][:300]}")
            if x["validation"]:
                lines.append(f"  validation[{x['task_id']}]: {json.dumps(x['validation'])}")
        if self.escalations:
            lines += ["", "ESCALATED TO HUMAN REVIEW:"] + [
                f"  - {e['task_id']}: {e['reason'][:300]}" for e in self.escalations
            ]
        return "\n".join(lines)


class AgentManager:
    def __init__(self, provider: LLMProvider, state: StateManager, config: dict, output_root=None, ai_log_dir=None):
        self.raw_provider = provider
        self.provider = GuardedProvider(provider)
        self.state = state
        self.config = config
        self.output_root = resolve_path(output_root or config["paths"]["outputs"])
        self.ai_log_dir = resolve_path(ai_log_dir or config["paths"]["ai_log"])
        self.policy = RetryPolicy(config["retry"]["max_attempts"], config["retry"]["backoff_seconds"])
        self.project_id = config.get("project_id", "crisis-sop-pipeline")
        self.structured_dir: Path | None = None

    def _log_both(self, level: str, message: str, task_id: str = "-", agent_id: str = "-", details: dict | None = None):
        fields = {"run_id": self.run_id, "task_id": task_id, "agent_id": agent_id, **(details or {})}
        getattr(self.log, level.lower(), self.log.info)(message, extra={"fields": fields})
        self.state.add_execution_log(self.run_id, level.upper(), message, task_id=task_id, agent_id=agent_id, details=details)

    # ---- planning ------------------------------------------------------------------------
    def plan(self, scenario: dict, project_id: str | None = None, require_human_review: bool = False,
             human_review_status: str = "PENDING") -> list:
        pid = project_id or scenario.get("scenario_id") or self.project_id
        specs = []
        for key, cls, deps in WORKFLOW:
            ctx = {
                "scenario": scenario,
                "project_id": pid,
                "structured_dir": str(self.structured_dir) if self.structured_dir else "",
                "db_path": self.state.db_path,
                "require_human_review": require_human_review,
                "human_review_status": human_review_status,
            }
            specs.append(
                TaskSpec(
                    task_id=key,
                    project_id=pid,
                    agent_id=cls.agent_id,
                    task_description=DESCRIPTIONS[key],
                    input_context=ctx,
                    expected_output_schema=cls.output_schema,
                    dependencies=list(deps),
                    acceptance_criteria=[
                        f"structured_output conforms to {sorted(cls.output_schema)}",
                        "execution completes without unresolved errors",
                    ],
                    retry_policy=self.policy,
                )
            )
        return specs

    # ---- execution -----------------------------------------------------------------------
    def run(
        self,
        scenario: dict,
        run_id: str | None = None,
        resume: bool = False,
        project_id: str | None = None,
        require_human_review: bool = False,
    ) -> RunReport:
        scenario = validate_scenario(scenario)
        run_id = run_id or f"run-{uuid.uuid4().hex[:8]}"
        pid = project_id or scenario.get("scenario_id") or self.project_id
        self.run_id = run_id
        self.project_id = pid
        self.run_dir = self.output_root / run_id
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.structured_dir = self.output_root / pid / run_id
        self.structured_dir.mkdir(parents=True, exist_ok=True)

        self.log = get_run_logger(run_id, self.run_dir / "execution.log")
        t0 = time.perf_counter()
        try:
            existing = self.state.get_run(run_id)
            if existing and not resume:
                raise ValueError(f"run '{run_id}' already exists; use resume or choose another run id")
            if existing:
                self.state.update_run_provider(run_id, self.provider.name, self.provider.model)
                require_human_review = bool(existing.get("require_human_review", require_human_review))
                hr_status = existing.get("human_review_status", "PENDING")
            else:
                hr_status = "PENDING"
                self.state.create_run(
                    run_id,
                    pid,
                    scenario,
                    self.provider.name,
                    self.provider.model,
                    self.config,
                    sop_title=scenario.get("sop_title", ""),
                    mock_mode=(self.provider.name == "mock"),
                    require_human_review=require_human_review,
                )

            self.specs = {
                s.task_id: s
                for s in self.plan(
                    scenario,
                    project_id=pid,
                    require_human_review=require_human_review,
                    human_review_status=hr_status,
                )
            }
            full_graph = DependencyGraph()
            for s in self.specs.values():
                full_graph.add(s.task_id, s.dependencies)
            full_graph.validate()
            levels = full_graph.levels()

            done = set()
            for s in self.specs.values():
                self.state.register_task(run_id, s, s.dependencies)
                st = self.state.get_state(run_id, s.task_id)
                if st == TaskState.APPROVED:
                    done.add(s.task_id)
                elif st != TaskState.PENDING:
                    self.state.force_reset(run_id, s.task_id, "resume")

            self._log_both(
                "info",
                "Pipeline execution started",
                details={"resume": resume, "already_approved": sorted(done), "require_human_review": require_human_review},
            )

            # Conditional human rejection branch
            if require_human_review and hr_status == "REJECTED":
                self.state.set_run_status(run_id, "REJECTED", finished=True)
                self._log_both("warning", "Pipeline stopped: human reviewer rejected SOP draft")
                report = self.build_report(run_id, levels, time.perf_counter() - t0)
                self._write_reports(report)
                self.export_transcripts(run_id)
                return report

            # Phase A: up to validation when human review gate is active and not yet approved
            if require_human_review and hr_status != "APPROVED":
                pre_graph = DependencyGraph()
                for s in self.specs.values():
                    if s.task_id in PRE_HUMAN_REVIEW_TASKS:
                        pre_graph.add(s.task_id, s.dependencies)
                pre_graph.validate()
                pre_done = done & PRE_HUMAN_REVIEW_TASKS
                sched = TaskScheduler(pre_graph, self.config["max_workers"])
                pre_done, failed, blocked = sched.run(self._execute_task, pre_done)
                if failed or len(pre_done) < len(PRE_HUMAN_REVIEW_TASKS):
                    self.state.set_run_status(run_id, "FAILED", finished=True)
                    self._log_both("error", "Pre-review pipeline failed", details={"failed": sorted(failed), "blocked": sorted(blocked)})
                    report = self.build_report(run_id, levels, time.perf_counter() - t0)
                    self._write_reports(report)
                    self.export_transcripts(run_id)
                    return report

                # Validation passed -> export draft SOP bundle & register document for preview/review
                self._export_draft_for_review(scenario, pid, run_id)
                self.state.set_run_status(run_id, "AWAITING_HUMAN_REVIEW", finished=False)
                self.state.escalate(run_id, "human_review", "Awaiting qualified human review approval before QA, documentation, and release.")
                self._log_both("info", "Awaiting qualified human review approval")
                report = self.build_report(run_id, levels, time.perf_counter() - t0)
                self._write_reports(report)
                self.export_transcripts(run_id)
                return report

            # Full execution (or post-approval continuation)
            sched = TaskScheduler(full_graph, self.config["max_workers"])
            done, failed, blocked = sched.run(self._execute_task, done)
            status = "COMPLETED" if len(done) == len(self.specs) else "FAILED"
            self.state.set_run_status(run_id, status, finished=True)
            self._log_both(
                "info" if status == "COMPLETED" else "warning",
                f"Pipeline execution finished with status {status}",
                details={"status": status, "failed": sorted(failed), "blocked": sorted(blocked)},
            )
            report = self.build_report(run_id, levels, time.perf_counter() - t0)
            self._write_reports(report)
            self.export_transcripts(run_id)
            return report
        finally:
            close_logger(self.log)

    def _export_draft_for_review(self, scenario: dict, project_id: str, run_id: str) -> None:
        try:
            gen = self.state.get_approved_output(run_id, "generation")
            res = self.state.get_approved_output(run_id, "research")
            val = self.state.get_approved_output(run_id, "validation")
            chapters = val.get("revised_chapters") or gen.get("chapters", [])
            sources = self.state.list_research_sources_as_registry_dicts(run_id) or res.get("sources", [])
            history = self.state.list_source_verification_history(run_id)
            bundle = export_sop_bundle(
                self.structured_dir / "sop",
                scenario,
                chapters,
                sources,
                validation_status="VALIDATED" if val.get("passed") else "FAILED",
                version="1.0-DRAFT",
                verification_history=history,
                claim_traceability=val.get("claim_traceability", []),
                citation_warnings=val.get("citation_warnings", []),
            )
            # Persist previous pre-regeneration snapshots + current validated version as structured JSON
            ver_dir = self.structured_dir / "versions"
            ver_dir.mkdir(parents=True, exist_ok=True)
            for snap in val.get("version_snapshots") or []:
                sv = self.state.save_sop_version(
                    execution_id=run_id,
                    project_id=project_id,
                    chapters=snap.get("chapters", []),
                    rubric_results=snap.get("rubric_results", []),
                    audit_report=val.get("audit_report", {}),
                    avg_rubric_score=float(snap.get("avg_rubric_score", 0.0)),
                    validation_score=float(val.get("validation_score", 0.0)),
                    label=snap.get("label", "pre-regen"),
                )
                (ver_dir / f"v{sv['version_number']}_sop.json").write_text(json.dumps(sv, indent=2), encoding="utf-8")
            final_sv = self.state.save_sop_version(
                execution_id=run_id,
                project_id=project_id,
                chapters=chapters,
                rubric_results=val.get("rubric_results", []),
                audit_report=val.get("audit_report", {}),
                avg_rubric_score=float(val.get("avg_chapter_rubric_score", val.get("validation_score", 0.0))),
                validation_score=float(val.get("validation_score", 0.0)),
                label="validated-draft",
            )
            (ver_dir / f"v{final_sv['version_number']}_sop.json").write_text(json.dumps(final_sv, indent=2), encoding="utf-8")
            title = scenario.get("sop_title") or f"Mental Wellness Crisis Response SOP: {scenario['name']}"
            self.state.save_document(
                {
                    "document_id": f"doc-{run_id}",
                    "execution_id": run_id,
                    "project_id": project_id,
                    "title": title,
                    "version": "1.0-DRAFT",
                    "format": "all",
                    "md_path": str(bundle["markdown"]),
                    "json_path": str(bundle["json"]),
                    "pdf_path": str(bundle["pdf"]),
                    "validation_status": "VALIDATED" if val.get("passed") else "FAILED",
                    "summary": {"chapter_count": len(chapters), "source_count": len(sources)},
                }
            )
        except Exception as e:
            self._log_both("warning", f"Could not export draft SOP bundle for review: {e}")

    def _dep_outputs(self, spec):
        return {d: self.state.get_approved_output(self.run_id, d) for d in spec.dependencies}

    def _escalate(self, task_id, reason):
        self.state.escalate(self.run_id, task_id, reason)
        self._log_both("warning", "Escalated to human review", task_id=task_id, details={"reason": reason[:500]})

    def _persist_agent_artifacts(self, key: str, result, scenario: dict) -> None:
        if key == "research" and result.status == "success":
            out = result.structured_output
            self.state.save_research_sources(self.run_id, out.get("sources", []), out.get("flags", []))
        elif key == "validation":
            val_file = self.structured_dir / "validation" / "validation_report.json"
            if not val_file.exists():
                val_file = self.run_dir / "validation_report.json"
            if val_file.exists():
                self.state.save_validation_report(self.run_id, json.loads(val_file.read_text(encoding="utf-8")))
        elif key == "documentation" and result.status == "success":
            sop_dir = self.structured_dir / "sop"
            md_p, json_p, pdf_p = sop_dir / "final_sop.md", sop_dir / "final_sop.json", sop_dir / "final_sop.pdf"
            title = scenario.get("sop_title") or f"Mental Wellness Crisis Response SOP: {scenario['name']}"
            self.state.save_document(
                {
                    "document_id": f"doc-{self.run_id}",
                    "execution_id": self.run_id,
                    "project_id": self.project_id,
                    "title": title,
                    "version": "1.0-DRAFT",
                    "format": "all",
                    "md_path": str(md_p if md_p.exists() else (self.run_dir / "SOP.md")),
                    "json_path": str(json_p) if json_p.exists() else "",
                    "pdf_path": str(pdf_p) if pdf_p.exists() else "",
                    "validation_status": "VALIDATED",
                    "summary": {"files": result.structured_output.get("files", [])},
                }
            )
        elif key == "release":
            rel_json = self.structured_dir / "release" / "release_report.json"
            rel_md = self.run_dir / "release_report.md"
            if rel_json.exists():
                data = json.loads(rel_json.read_text(encoding="utf-8"))
                self.state.save_release_report(
                    self.run_id,
                    bool(data.get("release_approved")),
                    data.get("checks", []),
                    str(rel_md),
                    "APPROVED FOR HUMAN REVIEW" if data.get("release_approved") else "BLOCKED",
                )

    def _execute_task(self, key: str) -> bool:
        spec, rid = self.specs[key], self.run_id
        policy = spec.retry_policy
        st = self.state
        scn = spec.input_context["scenario"]
        try:
            while True:
                if st.get_state(rid, key) == TaskState.PENDING:
                    st.transition(rid, key, TaskState.ASSIGNED)
                attempts = st.increment_attempts(rid, key)
                st.transition(rid, key, TaskState.IN_PROGRESS, {"attempt": attempts})
                self._log_both("info", f"Starting task '{key}' (attempt {attempts})", task_id=key, agent_id=spec.agent_id)
                rec = RecordingProvider(self.provider, st, rid, key, spec.agent_id)
                agent = AGENT_CLASSES[spec.agent_id](rec, self.run_dir, self.config)
                persisted_sources = st.list_research_sources_as_registry_dicts(rid)
                verification_history = st.list_source_verification_history(rid)
                run_spec = replace(
                    spec,
                    input_context={
                        **spec.input_context,
                        "run_id": rid,
                        "persisted_sources": persisted_sources,
                        "verification_history": verification_history,
                        "dependency_outputs": self._dep_outputs(spec),
                    },
                )
                result = agent.run(run_spec)
                st.save_result(rid, key, result, rec.usage())
                self._persist_agent_artifacts(key, result, scn)

                if result.status != "success":
                    retryable = result.execution_metadata.get("retryable", True)
                    if retryable and attempts < policy.max_attempts:
                        st.add_event(rid, key, "RETRY", {"attempt": attempts, "error": result.errors[-1][:300]})
                        self._log_both("warning", f"Retrying task '{key}': {result.errors[-1][:200]}", task_id=key, agent_id=spec.agent_id)
                        st.transition(rid, key, TaskState.ASSIGNED, {"reason": "retry"})
                        time.sleep(policy.backoff_seconds)
                        continue
                    st.transition(rid, key, TaskState.FAILED, {"error": result.errors[-1][:300]})
                    self._log_both("error", f"Task '{key}' failed: {result.errors[-1][:300]}", task_id=key, agent_id=spec.agent_id)
                    self._escalate(key, result.errors[-1])
                    return False

                st.transition(rid, key, TaskState.REVIEW)
                errs = validate_against(result.structured_output, spec.expected_output_schema)
                if errs:
                    result.validation_results["schema_errors"] = errs
                    result.errors = [f"schema validation failed: {errs}"]
                    st.save_result(rid, key, result, {"prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0})
                    if attempts < policy.max_attempts:
                        st.add_event(rid, key, "RETRY", {"attempt": attempts, "error": "schema validation"})
                        self._log_both("warning", f"Schema validation retry for '{key}'", task_id=key, agent_id=spec.agent_id)
                        st.transition(rid, key, TaskState.ASSIGNED, {"reason": "retry"})
                        continue
                    st.transition(rid, key, TaskState.FAILED, {"error": "schema validation"})
                    self._escalate(key, f"schema validation failed: {errs}")
                    return False

                # Conditional branch: QA test failure blocks release
                if key == "qa" and result.structured_output.get("status") == "failed":
                    self._log_both("error", "QA test suite reported failures; release will be blocked", task_id=key, agent_id=spec.agent_id)

                st.transition(rid, key, TaskState.APPROVED)
                self._log_both("info", f"Task '{key}' approved", task_id=key, agent_id=spec.agent_id, details={"duration_s": result.execution_metadata.get("duration_s", 0)})
                return True
        except Exception as e:  # defensive: a manager-side bug must not leave a task mid-flight
            self._log_both("error", f"Manager error in task '{key}': {e!r}", task_id=key, agent_id=spec.agent_id)
            try:
                if st.get_state(rid, key) in (TaskState.IN_PROGRESS, TaskState.REVIEW):
                    st.transition(rid, key, TaskState.FAILED, {"error": repr(e)})
                self._escalate(key, f"manager error: {e!r}")
            except Exception:
                pass
            return False

    # ---- reporting -----------------------------------------------------------------------
    def build_report(self, run_id, levels, duration) -> RunReport:
        run = self.state.get_run(run_id)
        tasks = []
        tot = {"prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0, "duration_s": duration}
        for t in self.state.list_tasks(run_id):
            errors = json.loads(t["errors_json"] or "[]")
            if t["state"] == "APPROVED":
                errors = []
            tasks.append(
                {
                    "task_id": t["task_id"],
                    "agent_id": t["agent_id"],
                    "state": t["state"],
                    "attempts": t["attempts"],
                    "stage": levels.get(t["task_id"], 0),
                    "tokens": t["prompt_tokens"] + t["completion_tokens"],
                    "duration_s": t["duration_s"],
                    "start_time": t.get("start_time"),
                    "completion_time": t.get("completion_time"),
                    "validation_result": t.get("validation_result", ""),
                    "depends_on": json.loads(t["depends_on"] or "[]"),
                    "errors": errors,
                    "validation": json.loads(t["validation_json"] or "{}") if t["state"] == "APPROVED" else {},
                }
            )
            tot["prompt_tokens"] += t["prompt_tokens"]
            tot["completion_tokens"] += t["completion_tokens"]
            tot["cost"] += t["cost"]
        return RunReport(
            run_id,
            run["status"],
            run["provider"],
            run["model"],
            tasks,
            tot,
            self.state.list_escalations(run_id),
        )

    def _write_reports(self, report: RunReport):
        (self.run_dir / "execution_report.json").write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        (self.run_dir / "execution_report.md").write_text("```\n" + report.to_text() + "\n```\n", encoding="utf-8")

    def export_transcripts(self, run_id):
        return export_transcripts(self.state, run_id, self.ai_log_dir)


def export_transcripts(state: StateManager, run_id: str, out_dir) -> list:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = state.list_transcripts(run_id)
    jl = out_dir / f"{run_id}.jsonl"
    jl.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    md = [f"# AI interaction transcript: {run_id}", "", f"{len(rows)} model calls.", ""]
    for r in rows:
        md += [
            f"## #{r['id']} {r['task_id']} / {r['tag']}  ({r['provider']} {r['model']})",
            "",
            f"tokens: {r['prompt_tokens']} + {r['completion_tokens']}  cost: ${r['cost']:.4f}"
            + (f"  ERROR: {r['error']}" if r["error"] else ""),
            "",
            "**Prompt**",
            "",
            "```",
            r["prompt"],
            "```",
            "",
            "**Response**",
            "",
            "```",
            r["response"],
            "```",
            "",
        ]
    mdp = out_dir / f"{run_id}.md"
    mdp.write_text("\n".join(md), encoding="utf-8")
    return [jl, mdp]
