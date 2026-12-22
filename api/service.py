"""Backend service layer orchestrating projects, async pipeline runs, reviews, documents, and settings."""
from __future__ import annotations

import copy
import json
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agents import AGENT_CLASSES
from config import ROOT, load_config, resolve_path
from database.init_db import init_db
from generators.pdf_export import export_sop_pdf
from generators.renderer import build_sop_json, export_sop_bundle, render_sop
from orchestrator import AgentManager, StateManager
from orchestrator.dependency_graph import DependencyGraph
from orchestrator.scenario import validate_scenario
from orchestrator.workflow import WORKFLOW
from providers import create_provider
from research.vector_store import create_vector_store
from schemas.api_models import (
    AgentStatusItem,
    DashboardSummaryResponse,
    DocumentDetailResponse,
    ExecutionLogItem,
    HealthResponse,
    HumanReviewRequest,
    HumanReviewResponse,
    PipelineResultsResponse,
    PipelineRunRequest,
    PipelineStartResponse,
    PipelineStatusResponse,
    ProjectCreateRequest,
    ProjectResponse,
    RagSearchRequest,
    RagSearchResponse,
    ResearchSourceItem,
    SettingsResponse,
    SettingsUpdateRequest,
    SopInputHistoryItem,
    SourceUrlCheckRequest,
    SourceVerificationRequest,
    SourceVerificationResponse,
    ValidationReportResponse,
    ConnectionTestResponse,
)

AGENT_NAMES = {cls.agent_id: cls.role for cls in AGENT_CLASSES.values()}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PipelineService:
    """Thread-safe backend service backing FastAPI endpoints."""

    def __init__(self, config: dict | None = None, db_path: str | Path | None = None, output_root: str | Path | None = None):
        self.base_config = copy.deepcopy(config or load_config())
        if db_path is not None:
            self.base_config["paths"]["db"] = str(db_path)
        if output_root is not None:
            self.base_config["paths"]["outputs"] = str(output_root)

        resolved_db = resolve_path(self.base_config["paths"]["db"])
        init_db(resolved_db)
        self.state = StateManager(resolved_db)
        self.output_root = resolve_path(self.base_config["paths"]["outputs"])
        self.output_root.mkdir(parents=True, exist_ok=True)
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="pipeline-worker")
        self._futures_lock = threading.Lock()
        self._futures: dict[str, Any] = {}

        g = DependencyGraph()
        for k, _, d in WORKFLOW:
            g.add(k, d)
        self._levels = g.levels()

    def close(self) -> None:
        self._executor.shutdown(wait=False)
        self.state.close()

    def _effective_config(self) -> dict:
        cfg = copy.deepcopy(self.base_config)
        cfg.setdefault("openrouter", {"model": "deepseek/deepseek-chat", "base_url": "https://openrouter.ai/api/v1", "api_key_env": "OPENROUTER_API_KEY", "timeout_seconds": 90})
        saved = self.state.get_settings()
        if "provider" in saved:
            cfg["provider"] = "gemini" if saved["provider"] == "openai" else saved["provider"]
        active_provider = cfg.get("provider", "mock")
        if "model" in saved:
            if active_provider == "openrouter":
                cfg["openrouter"]["model"] = saved["model"]
            else:
                cfg["gemini"]["model"] = saved["model"]
        if "api_key_env" in saved:
            if active_provider == "openrouter":
                cfg["openrouter"]["api_key_env"] = saved["api_key_env"]
            else:
                cfg["gemini"]["api_key_env"] = "GEMINI_API_KEY" if saved["api_key_env"] == "OPENAI_API_KEY" else saved["api_key_env"]
        if "mock_mode" in saved:
            cfg["mock_mode"] = bool(saved["mock_mode"])
        if "retry_max_attempts" in saved:
            cfg["retry"]["max_attempts"] = int(saved["retry_max_attempts"])
        if "retry_backoff_seconds" in saved:
            cfg["retry"]["backoff_seconds"] = float(saved["retry_backoff_seconds"])
        if "logging_level" in saved:
            cfg["logging_level"] = saved["logging_level"]
        if "qa_run_tests" in saved:
            cfg["qa"]["run_tests"] = bool(saved["qa_run_tests"])
        return cfg

    # ---- Projects ------------------------------------------------------------------------
    def create_project(self, req: ProjectCreateRequest) -> ProjectResponse:
        row = self.state.create_project(req.model_dump())
        return self._project_to_model(row)

    def list_projects(self) -> list[ProjectResponse]:
        return [self._project_to_model(r) for r in self.state.list_projects()]

    def get_project(self, project_id: str) -> ProjectResponse | None:
        row = self.state.get_project(project_id)
        return self._project_to_model(row) if row else None

    def list_sop_input_history(self, project_id: str | None = None, limit: int = 100) -> list[SopInputHistoryItem]:
        rows = self.state.list_sop_input_history(project_id=project_id, limit=limit)
        return [
            SopInputHistoryItem(
                id=r["id"],
                project_id=r["project_id"],
                execution_id=r.get("execution_id") or "",
                action=r.get("action") or "created",
                project_name=r["project_name"],
                sop_title=r["sop_title"],
                organization_type=r["organization_type"],
                target_audience=r.get("target_audience") or "",
                jurisdiction=r.get("jurisdiction") or "UNSPECIFIED",
                sop_scope=r.get("sop_scope") or "",
                required_chapters=json.loads(r.get("required_chapters_json") or "[]"),
                additional_requirements=r.get("additional_requirements") or "",
                roles=json.loads(r.get("roles_json") or "[]"),
                provider=r.get("provider") or "mock",
                model=r.get("model") or "mock-deterministic-v1",
                output_format=r.get("output_format") or "all",
                mock_mode=bool(r.get("mock_mode", 1)),
                entered_at=r["entered_at"],
            )
            for r in rows
        ]

    @staticmethod
    def _project_to_model(row: dict) -> ProjectResponse:
        return ProjectResponse(
            project_id=row["project_id"],
            project_name=row["project_name"],
            sop_title=row["sop_title"],
            organization_type=row["organization_type"],
            target_audience=row["target_audience"],
            jurisdiction=row["jurisdiction"],
            sop_scope=row["sop_scope"],
            required_chapters=json.loads(row["required_chapters_json"] or "[]"),
            additional_requirements=row.get("additional_requirements") or "",
            roles=json.loads(row["roles_json"] or "[]"),
            provider=row["provider"],
            model=row["model"],
            output_format=row["output_format"],
            mock_mode=bool(row["mock_mode"]),
            synthetic=True,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    # ---- Pipeline execution --------------------------------------------------------------
    def start_pipeline(self, req: PipelineRunRequest) -> PipelineStartResponse:
        proj = self.state.get_project(req.project_id)
        if not proj:
            raise LookupError(f"Unknown project_id '{req.project_id}'")

        cfg = self._effective_config()
        mock_mode = req.mock_mode if req.mock_mode is not None else bool(proj["mock_mode"])
        provider_name = "mock" if mock_mode else (req.provider or proj["provider"] or cfg["provider"])
        if provider_name == "openai":
            provider_name = "gemini"
        if provider_name == "deepseek":
            provider_name = "openrouter"
        default_model = (
            "mock-deterministic-v1"
            if provider_name == "mock"
            else (cfg["openrouter"]["model"] if provider_name == "openrouter" else cfg["gemini"]["model"])
        )
        model = req.model or proj["model"] or default_model
        if provider_name in ("gemini", "openrouter") and model in ("mock-deterministic-v1", "gpt-4o-mini", ""):
            model = default_model
        if provider_name == "mock" and not model:
            model = "mock-deterministic-v1"

        scenario = json.loads(proj["scenario_json"])
        scenario["synthetic"] = True
        scenario.setdefault("sop_title", proj["sop_title"])
        scenario.setdefault("required_chapters", json.loads(proj["required_chapters_json"] or "[]"))
        validate_scenario(scenario)

        cfg["qa"]["run_tests"] = bool(req.run_tests)
        execution_id = f"exec-{uuid.uuid4().hex[:8]}"

        # Pre-create the run row immediately so status polling works right away
        self.state.create_run(
            execution_id,
            proj["project_id"],
            scenario,
            provider_name,
            model,
            cfg,
            sop_title=proj["sop_title"],
            mock_mode=mock_mode,
            require_human_review=req.require_human_approval,
        )
        self.state.add_execution_log(
            execution_id,
            "INFO",
            "Pipeline execution queued",
            details={"project_id": proj["project_id"], "provider": provider_name, "mock_mode": mock_mode},
        )
        self.state.link_or_record_sop_input(
            proj,
            execution_id=execution_id,
            provider=provider_name,
            model=model,
            output_format=req.output_format or proj.get("output_format") or "all",
            mock_mode=mock_mode,
        )

        # Register tasks immediately in PENDING state for immediate UI visibility
        provider = create_provider(provider_name, cfg, model=model, mock_mode=mock_mode)
        mgr = AgentManager(provider, self.state, cfg, output_root=self.output_root)
        mgr.structured_dir = self.output_root / proj["project_id"] / execution_id
        for spec in mgr.plan(scenario, project_id=proj["project_id"], require_human_review=req.require_human_approval):
            self.state.register_task(execution_id, spec, spec.dependencies)

        fut = self._executor.submit(
            self._run_worker,
            mgr,
            scenario,
            execution_id,
            True,  # resume=True because we pre-created the run row in PENDING
            proj["project_id"],
            req.require_human_approval,
        )
        with self._futures_lock:
            self._futures[execution_id] = fut

        return PipelineStartResponse(
            execution_id=execution_id,
            project_id=proj["project_id"],
            status="RUNNING",
            provider=provider_name,
            model=model,
            mock_mode=mock_mode,
            message="Pipeline execution started asynchronously.",
        )

    def _run_worker(
        self,
        mgr: AgentManager,
        scenario: dict,
        execution_id: str,
        resume: bool,
        project_id: str,
        require_human_review: bool,
    ) -> None:
        try:
            mgr.run(
                scenario,
                run_id=execution_id,
                resume=resume,
                project_id=project_id,
                require_human_review=require_human_review,
            )
        except Exception as e:
            self.state.add_execution_log(execution_id, "ERROR", f"Unhandled pipeline worker error: {e}")
            self.state.set_run_status(execution_id, "FAILED", finished=True)

    def wait_for_execution(self, execution_id: str, timeout: float = 30.0) -> None:
        """Helper mainly for synchronous tests."""
        with self._futures_lock:
            fut = self._futures.get(execution_id)
        if fut is not None:
            fut.result(timeout=timeout)

    def get_status(self, execution_id: str) -> PipelineStatusResponse | None:
        run = self.state.get_run(execution_id)
        if not run:
            return None
        agents = self.get_agents(execution_id) or []
        approved = sum(1 for a in agents if a.state == "APPROVED")
        total = len(agents) or len(WORKFLOW)
        progress = int(100 * approved / max(total, 1))
        duration_s = 0.0
        try:
            end = datetime.fromisoformat(run["finished_at"]) if run["finished_at"] else datetime.now(timezone.utc)
            duration_s = round(max(0.0, (end - datetime.fromisoformat(run["started_at"])).total_seconds()), 2)
        except Exception:
            pass
        return PipelineStatusResponse(
            execution_id=execution_id,
            project_id=run["project_id"],
            sop_title=run.get("sop_title") or "",
            status=run["status"],
            provider=run["provider"],
            model=run["model"],
            mock_mode=bool(run.get("mock_mode", 1)),
            human_review_status=run.get("human_review_status") or "PENDING",
            progress_percent=progress,
            approved_tasks=approved,
            total_tasks=total,
            started_at=run["started_at"],
            finished_at=run.get("finished_at"),
            duration_s=duration_s,
            agents=agents,
            escalations=self.state.list_escalations(execution_id),
        )

    def get_agents(self, execution_id: str) -> list[AgentStatusItem] | None:
        run = self.state.get_run(execution_id)
        if not run:
            return None
        items: list[AgentStatusItem] = []
        for t in self.state.list_tasks(execution_id):
            errors = json.loads(t["errors_json"] or "[]")
            if t["state"] == "APPROVED":
                errors = []
            val_json = json.loads(t["validation_json"] or "{}")
            attempts = int(t["attempts"] or 0)
            items.append(
                AgentStatusItem(
                    task_id=t["task_id"],
                    agent_id=t["agent_id"],
                    agent_name=AGENT_NAMES.get(t["agent_id"], t["agent_id"]),
                    state=t["state"],
                    stage=self._levels.get(t["task_id"], 0),
                    start_time=t.get("start_time"),
                    completion_time=t.get("completion_time"),
                    duration_s=round(float(t.get("duration_s") or 0.0), 4),
                    attempts=attempts,
                    retry_count=max(0, attempts - 1),
                    depends_on=json.loads(t["depends_on"] or "[]"),
                    validation_result=t.get("validation_result") or "",
                    validation_details=val_json,
                    errors=errors,
                    tokens=int(t.get("prompt_tokens") or 0) + int(t.get("completion_tokens") or 0),
                )
            )
        return items

    def get_logs(self, execution_id: str) -> list[ExecutionLogItem] | None:
        run = self.state.get_run(execution_id)
        if not run:
            return None
        rows = self.state.list_execution_logs(execution_id)
        if rows:
            return [
                ExecutionLogItem(
                    id=r["id"],
                    ts=r["ts"],
                    level=r["level"],
                    task_id=r["task_id"],
                    agent_id=r["agent_id"],
                    message=r["message"],
                    details=json.loads(r["details_json"] or "{}"),
                )
                for r in rows
            ]
        # Fallback to events if execution_logs was empty (e.g. legacy CLI runs)
        return [
            ExecutionLogItem(
                id=e["id"],
                ts=e["ts"],
                level="INFO",
                task_id=e["task_id"],
                agent_id="-",
                message=e["event_type"],
                details=json.loads(e["detail_json"] or "{}"),
            )
            for e in self.state.list_events(execution_id)
        ]

    @staticmethod
    def _source_row_to_item(r: dict, history_by_id: dict[str, list[dict]] | None = None) -> ResearchSourceItem:
        sid = r["source_id"]
        return ResearchSourceItem(
            source_id=sid,
            title=r["title"],
            organization=r["organization"],
            publication_date=r.get("publication_date") or None,
            publication_year=r.get("publication_year") or None,
            document_version=r.get("document_version") or None,
            jurisdiction=r.get("jurisdiction") or None,
            url=r.get("url") or None,
            url_is_landing_page=bool(r.get("url_is_landing_page", 0)),
            provision=r.get("provision") or None,
            suggested_provision=r.get("suggested_provision") or None,
            related_claims=json.loads(r.get("related_claims_json") or "[]"),
            verification_status=r["verification_status"],
            evidence_type=r["evidence_type"],
            flags=json.loads(r.get("flags_json") or "[]"),
            reviewer_name=r.get("reviewer_name") or None,
            verified_at=r.get("verified_at") or None,
            review_notes=r.get("review_notes") or None,
            discovered_by=r.get("discovered_by") or "registry",
            legal_review_confirmed=bool(r.get("legal_review_confirmed", 0)),
            legal_currency_notes=r.get("legal_currency_notes") or None,
            url_check_status=r.get("url_check_status") or None,
            url_checked_at=r.get("url_checked_at") or None,
            verification_history=(history_by_id or {}).get(sid, []),
        )

    def list_sources(self, execution_id: str) -> list[ResearchSourceItem] | None:
        run = self.state.get_run(execution_id)
        if not run:
            return None
        hist = self.state.list_source_verification_history(execution_id)
        by_id: dict[str, list[dict]] = {}
        for h in hist:
            by_id.setdefault(h["source_id"], []).append(h)
        return [self._source_row_to_item(r, by_id) for r in self.state.list_research_sources(execution_id)]

    def get_source_history(self, execution_id: str) -> list[dict] | None:
        if not self.state.get_run(execution_id):
            return None
        return self.state.list_source_verification_history(execution_id)

    def review_source(
        self, execution_id: str, source_id: str, req: SourceVerificationRequest
    ) -> SourceVerificationResponse:
        run = self.state.get_run(execution_id)
        if not run:
            raise LookupError(f"Unknown execution_id '{execution_id}'")
        updated = self.state.update_source_verification(
            execution_id,
            source_id,
            new_status=req.status,
            reviewer_name=req.reviewer_name,
            review_notes=req.review_notes,
            actor_type=req.actor_type,
            explicit_confirmation=req.explicit_confirmation,
            url=req.url,
            provision=req.provision,
            url_is_landing_page=req.url_is_landing_page,
            publication_year=req.publication_year,
            publication_date=req.publication_date,
            document_version=req.document_version,
            jurisdiction=req.jurisdiction,
            legal_review_confirmed=req.legal_review_confirmed,
            legal_currency_notes=req.legal_currency_notes,
            related_claims=req.related_claims,
        )
        self.state.add_execution_log(
            execution_id,
            "INFO" if updated["status"] == "verified" else "WARNING",
            f"Source '{source_id}' marked {updated['status'].upper()} by {req.reviewer_name}",
            task_id="source_verification",
            details={"source_id": source_id, "status": updated["status"], "notes": req.review_notes},
        )
        self._refresh_exported_sop_if_present(execution_id, run)
        sources = self.list_sources(execution_id) or []
        item = next(s for s in sources if s.source_id == source_id)
        return SourceVerificationResponse(
            execution_id=execution_id,
            source=item,
            message=f"Source '{source_id}' updated to '{updated['status']}' by {req.reviewer_name}.",
        )

    def check_source_url(
        self, execution_id: str, source_id: str, req: SourceUrlCheckRequest
    ) -> ResearchSourceItem:
        if not self.state.get_run(execution_id):
            raise LookupError(f"Unknown execution_id '{execution_id}'")
        self.state.record_source_url_check(
            execution_id,
            source_id,
            accessible=req.accessible,
            http_status=req.http_status,
            detail=req.detail,
        )
        sources = self.list_sources(execution_id) or []
        return next(s for s in sources if s.source_id == source_id)

    def _refresh_exported_sop_if_present(self, execution_id: str, run: dict) -> None:
        """Regenerate exported SOP artifacts if generation already completed so source statuses stay in sync."""
        doc_row = self.state.get_document_by_execution(execution_id)
        gen_task = self.state.get_task(execution_id, "generation")
        if not doc_row or not gen_task or gen_task["state"] != "APPROVED":
            return
        try:
            gen = json.loads(gen_task["output_json"])
            chapters = gen.get("chapters", [])
            sources = self.state.list_research_sources_as_registry_dicts(execution_id)
            history = self.state.list_source_verification_history(execution_id)
            val_row = self.state.get_validation_report(execution_id)
            claim_trace = json.loads(val_row.get("claim_traceability_json") or "[]") if val_row else []
            cit_warnings = json.loads(val_row.get("citation_warnings_json") or "[]") if val_row else []
            scenario = json.loads(run["scenario_json"])
            sdir = self.output_root / run["project_id"] / execution_id / "sop"
            bundle = export_sop_bundle(
                sdir,
                scenario,
                chapters,
                sources,
                validation_status=doc_row.get("validation_status", "VALIDATED"),
                version=doc_row.get("version", "1.0-DRAFT"),
                verification_history=history,
                claim_traceability=claim_trace,
                citation_warnings=cit_warnings,
            )
            flat_sop = self.output_root / execution_id / "SOP.md"
            if flat_sop.exists():
                flat_sop.write_text(
                    render_sop(
                        scenario,
                        chapters,
                        sources,
                        verification_history=history,
                        claim_traceability=claim_trace,
                        citation_warnings=cit_warnings,
                    ),
                    encoding="utf-8",
                )
            self.state.save_document(
                {
                    "document_id": doc_row["document_id"],
                    "execution_id": execution_id,
                    "project_id": run["project_id"],
                    "title": doc_row["title"],
                    "version": doc_row.get("version", "1.0-DRAFT"),
                    "format": doc_row.get("format", "all"),
                    "md_path": str(bundle["markdown"]),
                    "json_path": str(bundle["json"]),
                    "pdf_path": str(bundle["pdf"]),
                    "validation_status": doc_row.get("validation_status", "VALIDATED"),
                    "summary": {"chapter_count": len(chapters), "source_count": len(sources)},
                }
            )
        except Exception:
            pass

    def get_results(self, execution_id: str) -> PipelineResultsResponse | None:
        run = self.state.get_run(execution_id)
        if not run:
            return None
        doc_row = self.state.get_document_by_execution(execution_id)
        doc_detail = self.get_document(doc_row["document_id"]) if doc_row else None

        hist = self.state.list_source_verification_history(execution_id)
        hist_by_id: dict[str, list[dict]] = {}
        for h in hist:
            hist_by_id.setdefault(h["source_id"], []).append(h)

        src_rows = self.state.list_research_sources(execution_id)
        sources = [self._source_row_to_item(r, hist_by_id) for r in src_rows]

        val_row = self.state.get_validation_report(execution_id)
        val_resp = None
        if val_row:
            val_resp = ValidationReportResponse(
                execution_id=execution_id,
                validation_score=float(val_row["validation_score"]),
                passed=bool(val_row["passed"]),
                rubric_results=json.loads(val_row["rubric_results_json"] or "[]"),
                missing_requirements=json.loads(val_row["missing_requirements_json"] or "[]"),
                citation_problems=json.loads(val_row["citation_problems_json"] or "[]"),
                citation_warnings=json.loads(val_row.get("citation_warnings_json") or "[]"),
                claim_traceability=json.loads(val_row.get("claim_traceability_json") or "[]"),
                unverified_sources=json.loads(val_row.get("unverified_sources_json") or "[]"),
                safety_flags=json.loads(val_row["safety_flags_json"] or "[]"),
                contradictions=json.loads(val_row["contradictions_json"] or "[]"),
                feedback=json.loads(val_row["feedback_json"] or "[]"),
                audit_report=json.loads(val_row.get("audit_report_json") or "{}"),
                human_review_status=run.get("human_review_status") or "PENDING",
                reviewer=run.get("reviewer") or None,
                reviewer_comments=run.get("reviewer_comments") or None,
                reviewed_at=run.get("reviewed_at"),
            )

        qa_task = self.state.get_task(execution_id, "qa")
        qa_report = json.loads(qa_task["output_json"]) if qa_task and qa_task.get("output_json") else {}

        rel_row = self.state.get_release_report(execution_id)
        rel_report = {}
        if rel_row:
            rel_report = {
                "release_approved": bool(rel_row["release_approved"]),
                "checks": json.loads(rel_row["checks_json"] or "[]"),
                "summary": rel_row["summary"],
                "report_path": rel_row["report_path"],
                "created_at": rel_row["created_at"],
            }

        sdir = self.output_root / run["project_id"] / execution_id
        outputs = {}
        for key, rel in (
            ("sop_md", "sop/final_sop.md"),
            ("sop_json", "sop/final_sop.json"),
            ("sop_pdf", "sop/final_sop.pdf"),
            ("research_json", "research/source_registry.json"),
            ("validation_json", "validation/validation_report.json"),
            ("qa_json", "qa/test_report.json"),
            ("release_json", "release/release_report.json"),
        ):
            p = sdir / rel
            if p.exists():
                outputs[key] = str(p)

        return PipelineResultsResponse(
            execution_id=execution_id,
            project_id=run["project_id"],
            status=run["status"],
            human_review_status=run.get("human_review_status") or "PENDING",
            document=doc_detail,
            research_sources=sources,
            source_verification_history=hist,
            validation_report=val_resp,
            qa_report=qa_report,
            release_report=rel_report,
            outputs=outputs,
        )

    # ---- Human review & resume -----------------------------------------------------------
    def approve_execution(self, execution_id: str, req: HumanReviewRequest) -> HumanReviewResponse:
        run = self.state.get_run(execution_id)
        if not run:
            raise LookupError(f"Unknown execution_id '{execution_id}'")
        val_task = self.state.get_task(execution_id, "validation")
        if not val_task or val_task["state"] != "APPROVED":
            raise ValueError("Cannot approve execution before validation passes.")

        ts = self.state.set_human_review(execution_id, "APPROVED", req.reviewer, req.comments)
        self.state.add_execution_log(
            execution_id,
            "INFO",
            f"Human review APPROVED by {req.reviewer}",
            task_id="human_review",
            details={"comments": req.comments},
        )

        # Resume asynchronously to execute QA, Documentation, Release
        cfg = json.loads(run["config_json"] or "{}") or self._effective_config()
        scenario = json.loads(run["scenario_json"])
        mock_mode = bool(run.get("mock_mode", 1))
        provider = create_provider(run["provider"], cfg, model=run["model"], mock_mode=mock_mode)
        mgr = AgentManager(provider, self.state, cfg, output_root=self.output_root)
        fut = self._executor.submit(
            self._run_worker,
            mgr,
            scenario,
            execution_id,
            True,
            run["project_id"],
            bool(run.get("require_human_review", 1)),
        )
        with self._futures_lock:
            self._futures[execution_id] = fut

        return HumanReviewResponse(
            execution_id=execution_id,
            human_review_status="APPROVED",
            pipeline_status="RUNNING",
            reviewer=req.reviewer,
            comments=req.comments,
            reviewed_at=ts,
            message="Approved. Resuming QA, documentation, and release stages.",
        )

    def reject_execution(self, execution_id: str, req: HumanReviewRequest) -> HumanReviewResponse:
        run = self.state.get_run(execution_id)
        if not run:
            raise LookupError(f"Unknown execution_id '{execution_id}'")

        ts = self.state.set_human_review(execution_id, "REJECTED", req.reviewer, req.comments)
        self.state.set_run_status(execution_id, "REJECTED", finished=True)
        self.state.escalate(execution_id, "human_review", f"Rejected by {req.reviewer}: {req.comments}")
        self.state.add_execution_log(
            execution_id,
            "WARNING",
            f"Human review REJECTED by {req.reviewer}",
            task_id="human_review",
            details={"comments": req.comments},
        )
        self.state.save_release_report(
            execution_id,
            False,
            [{"name": "Qualified human review approved", "status": "FAIL", "detail": f"Rejected: {req.comments}"}],
            "",
            "BLOCKED (Human Review Rejected)",
        )
        return HumanReviewResponse(
            execution_id=execution_id,
            human_review_status="REJECTED",
            pipeline_status="REJECTED",
            reviewer=req.reviewer,
            comments=req.comments,
            reviewed_at=ts,
            message="Rejected by human reviewer. Downstream QA and release are blocked.",
        )

    def resume_execution(self, execution_id: str) -> PipelineStartResponse:
        run = self.state.get_run(execution_id)
        if not run:
            raise LookupError(f"Unknown execution_id '{execution_id}'")
        if run["status"] == "COMPLETED":
            raise ValueError("Execution is already COMPLETED.")
        if run.get("human_review_status") == "REJECTED":
            raise ValueError("Rejected executions cannot be resumed directly; start a new execution after fixing issues.")

        cfg = json.loads(run["config_json"] or "{}") or self._effective_config()
        scenario = json.loads(run["scenario_json"])
        mock_mode = bool(run.get("mock_mode", 1))
        provider = create_provider(run["provider"], cfg, model=run["model"], mock_mode=mock_mode)
        mgr = AgentManager(provider, self.state, cfg, output_root=self.output_root)
        self.state.add_execution_log(execution_id, "INFO", "Resuming pipeline execution")

        fut = self._executor.submit(
            self._run_worker,
            mgr,
            scenario,
            execution_id,
            True,
            run["project_id"],
            bool(run.get("require_human_review", 0)),
        )
        with self._futures_lock:
            self._futures[execution_id] = fut

        return PipelineStartResponse(
            execution_id=execution_id,
            project_id=run["project_id"],
            status="RUNNING",
            provider=run["provider"],
            model=run["model"],
            mock_mode=mock_mode,
            message="Pipeline execution resumed asynchronously.",
        )

    # ---- Documents -----------------------------------------------------------------------
    def _doc_candidates(self, row: dict, path_col: str, filename: str) -> list[Path]:
        candidates: list[Path] = []
        raw = row.get(path_col)
        if raw:
            candidates.append(Path(raw))
        pid = row.get("project_id") or ""
        eid = row.get("execution_id") or ""
        if pid and eid:
            candidates.append(self.output_root / pid / eid / "sop" / filename)
            candidates.append(ROOT / "outputs" / pid / eid / "sop" / filename)
        return candidates

    def _find_existing_doc_path(self, row: dict, path_col: str, filename: str) -> Path | None:
        for cand in self._doc_candidates(row, path_col, filename):
            if cand.is_file() and cand.stat().st_size > 0:
                return cand
        return None

    def _build_sop_payload_from_db(self, row: dict) -> dict | None:
        eid = row.get("execution_id") or ""
        run = self.state.get_run(eid)
        gen_task = self.state.get_task(eid, "generation")
        if not run or not gen_task or not gen_task.get("output_json"):
            return None
        gen = json.loads(gen_task["output_json"])
        chapters = gen.get("chapters", [])
        if not chapters:
            return None
        scenario = json.loads(run["scenario_json"])
        sources = self.state.list_research_sources_as_registry_dicts(eid)
        history = self.state.list_source_verification_history(eid)
        val_row = self.state.get_validation_report(eid)
        claim_trace = json.loads(val_row.get("claim_traceability_json") or "[]") if val_row else []
        cit_warnings = json.loads(val_row.get("citation_warnings_json") or "[]") if val_row else []
        return build_sop_json(
            scenario,
            chapters,
            sources,
            validation_status=row.get("validation_status", "PENDING"),
            version=row.get("version", "1.0-DRAFT"),
            verification_history=history,
            claim_traceability=claim_trace,
            citation_warnings=cit_warnings,
        )

    def _resolve_document_path(self, row: dict, fmt_norm: str, generate_if_missing: bool = True) -> Path:
        meta = {
            "markdown": ("md_path", "final_sop.md"),
            "md": ("md_path", "final_sop.md"),
            "json": ("json_path", "final_sop.json"),
            "pdf": ("pdf_path", "final_sop.pdf"),
        }
        path_col, filename = meta[fmt_norm]
        existing = self._find_existing_doc_path(row, path_col, filename)
        if existing:
            return existing
        target = self.output_root / (row.get("project_id") or "unknown") / (row.get("execution_id") or "unknown") / "sop" / filename
        if not generate_if_missing:
            return target

        # Regenerate missing PDF/JSON/MD on demand so downloads work even if stored absolute paths moved (e.g. Vercel).
        json_existing = self._find_existing_doc_path(row, "json_path", "final_sop.json")
        payload = json.loads(json_existing.read_text(encoding="utf-8")) if json_existing else self._build_sop_payload_from_db(row)
        if payload:
            target.parent.mkdir(parents=True, exist_ok=True)
            if fmt_norm == "pdf":
                export_sop_pdf(payload, target)
                return target
            if fmt_norm == "json":
                target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
                return target
            if fmt_norm in ("md", "markdown"):
                run = self.state.get_run(row.get("execution_id") or "")
                scenario = json.loads(run["scenario_json"]) if run and run.get("scenario_json") else payload.get("scenario", {})
                md_text = render_sop(
                    scenario,
                    payload.get("chapters", []),
                    payload.get("sources_list", []),
                    verification_history=payload.get("verification_history", []),
                    claim_traceability=payload.get("claim_traceability", []),
                    citation_warnings=payload.get("citation_warnings", []),
                )
                target.write_text(md_text, encoding="utf-8")
                return target
        return target

    def get_document(self, document_id: str) -> DocumentDetailResponse | None:
        row = self.state.get_document(document_id)
        if not row:
            return None
        md_text = ""
        json_obj: dict[str, Any] = {}
        available: list[str] = []
        md_p = self._find_existing_doc_path(row, "md_path", "final_sop.md")
        json_p = self._find_existing_doc_path(row, "json_path", "final_sop.json")
        pdf_p = self._find_existing_doc_path(row, "pdf_path", "final_sop.pdf")
        if md_p:
            md_text = md_p.read_text(encoding="utf-8")
            available.append("markdown")
        if json_p:
            json_obj = json.loads(json_p.read_text(encoding="utf-8"))
            available.append("json")
        if pdf_p or json_p:
            available.append("pdf")

        return DocumentDetailResponse(
            document_id=row["document_id"],
            execution_id=row["execution_id"],
            project_id=row["project_id"],
            title=row["title"],
            version=row["version"],
            format=row["format"],
            validation_status=row["validation_status"],
            available_formats=available,
            created_at=row["created_at"],
            chapters=json_obj.get("chapters", []),
            source_citations=json_obj.get("sources_list", []),
            markdown_content=md_text,
            json_content=json_obj,
        )

    def get_document_file(self, document_id: str, fmt: str = "markdown") -> tuple[Path, str, str]:
        row = self.state.get_document(document_id)
        if not row:
            raise LookupError(f"Unknown document_id '{document_id}'")
        fmt_norm = fmt.lower().strip()
        if fmt_norm in ("md", "markdown"):
            p = self._resolve_document_path(row, fmt_norm)
            return p, "text/markdown; charset=utf-8", f"{row['document_id']}.md"
        if fmt_norm == "json":
            p = self._resolve_document_path(row, fmt_norm)
            return p, "application/json", f"{row['document_id']}.json"
        if fmt_norm == "pdf":
            p = self._resolve_document_path(row, fmt_norm)
            return p, "application/pdf", f"{row['document_id']}.pdf"
        raise ValueError("Unsupported format. Use markdown, json, or pdf.")

    def _vector_store(self):
        cfg = self._effective_config()
        qcfg = cfg.get("qdrant", {})
        return create_vector_store(
            config=cfg,
            db_path=self.state.db_path,
            collection=qcfg.get("collection") or "crisis_sop_evidence",
        )

    def get_rag_status(self) -> dict[str, Any]:
        return self._vector_store().collection_info()

    def search_rag(self, req: RagSearchRequest) -> RagSearchResponse:
        store = self._vector_store()
        hits = store.search(req.query, top_k=req.top_k, execution_id=req.execution_id)
        return RagSearchResponse(backend=store.backend, collection=store.collection, query=req.query, hits=hits)

    # ---- Dashboard / History / Settings / Health -----------------------------------------
    def get_dashboard_summary(self) -> DashboardSummaryResponse:
        projects = self.state.list_projects()
        runs = list(reversed(self.state.list_runs()))
        successful = sum(1 for r in runs if r["status"] == "COMPLETED")
        failed = sum(1 for r in runs if r["status"] in ("FAILED", "REJECTED"))
        pending_hr = sum(1 for r in runs if r["status"] == "AWAITING_HUMAN_REVIEW")
        running = sum(1 for r in runs if r["status"] == "RUNNING")

        overall = "IDLE"
        if running > 0:
            overall = "RUNNING"
        elif pending_hr > 0:
            overall = "AWAITING_HUMAN_REVIEW"
        elif runs:
            overall = runs[0]["status"]

        latest = [
            {
                "execution_id": r["run_id"],
                "project_id": r["project_id"],
                "sop_title": r.get("sop_title") or r["scenario_id"],
                "provider": r["provider"],
                "model": r["model"],
                "status": r["status"],
                "human_review_status": r.get("human_review_status") or "PENDING",
                "started_at": r["started_at"],
                "finished_at": r.get("finished_at"),
            }
            for r in runs[:15]
        ]
        return DashboardSummaryResponse(
            total_projects=len(projects),
            total_executions=len(runs),
            successful_executions=successful,
            failed_executions=failed,
            pending_human_reviews=pending_hr,
            running_executions=running,
            overall_pipeline_status=overall,
            latest_executions=latest,
        )

    def list_executions(self) -> list[dict]:
        return list(reversed(self.state.list_runs()))

    def get_execution_report_file(self, execution_id: str) -> Path:
        run = self.state.get_run(execution_id)
        if not run:
            raise LookupError(f"Unknown execution_id '{execution_id}'")
        p = self.output_root / execution_id / "execution_report.json"
        if not p.exists():
            alt = ROOT / "outputs" / execution_id / "execution_report.json"
            if alt.exists():
                return alt
            raise LookupError("Execution report not generated yet.")
        return p

    def get_audit_report_file(self, execution_id: str) -> Path:
        run = self.state.get_run(execution_id)
        if not run:
            raise LookupError(f"Unknown execution_id '{execution_id}'")
        pid = run.get("project_id") or ""
        candidates = [
            self.output_root / pid / execution_id / "validation" / "audit.json",
            self.output_root / execution_id / "audit.json",
            ROOT / "outputs" / pid / execution_id / "validation" / "audit.json",
            ROOT / "outputs" / execution_id / "audit.json",
        ]
        for c in candidates:
            if c.is_file() and c.stat().st_size > 0:
                return c
        # Regenerate audit.json on demand from SQLite validation_reports (works on Vercel & older runs).
        val_row = self.state.get_validation_report(execution_id)
        if not val_row:
            raise LookupError("Audit report not generated yet.")
        payload = {
            "execution_id": execution_id,
            "validation_score": float(val_row["validation_score"]),
            "passed": bool(val_row["passed"]),
            "audit_report": json.loads(val_row.get("audit_report_json") or "{}"),
            "rubric_results": json.loads(val_row.get("rubric_results_json") or "[]"),
            "safety_flags": json.loads(val_row.get("safety_flags_json") or "[]"),
            "citation_problems": json.loads(val_row.get("citation_problems_json") or "[]"),
            "citation_warnings": json.loads(val_row.get("citation_warnings_json") or "[]"),
            "contradictions": json.loads(val_row.get("contradictions_json") or "[]"),
            "disclaimer": "AI-generated SOP content is not legal advice or clinical approval.",
        }
        target = self.output_root / execution_id / "audit.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return target

    def list_sop_versions(self, execution_id: str) -> list[dict]:
        if not self.state.get_run(execution_id):
            raise LookupError(f"Unknown execution_id '{execution_id}'")
        rows = self.state.list_sop_versions(execution_id)
        return [
            {
                "version_number": r["version_number"],
                "execution_id": r["execution_id"],
                "project_id": r["project_id"],
                "label": r.get("label") or f"v{r['version_number']}",
                "avg_rubric_score": float(r.get("avg_rubric_score") or 0.0),
                "validation_score": float(r.get("validation_score") or 0.0),
                "audit_verdict": r.get("audit_verdict") or "",
                "chapter_count": len(json.loads(r.get("chapters_json") or "[]")),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def get_sop_version(self, execution_id: str, version_number: int) -> dict:
        row = self.state.get_sop_version(execution_id, version_number)
        if not row:
            raise LookupError(f"Version {version_number} not found for execution '{execution_id}'")
        return {
            "version_number": row["version_number"],
            "execution_id": row["execution_id"],
            "project_id": row["project_id"],
            "label": row.get("label") or f"v{row['version_number']}",
            "avg_rubric_score": float(row.get("avg_rubric_score") or 0.0),
            "validation_score": float(row.get("validation_score") or 0.0),
            "audit_verdict": row.get("audit_verdict") or "",
            "chapters": json.loads(row.get("chapters_json") or "[]"),
            "rubric_results": json.loads(row.get("rubric_results_json") or "[]"),
            "audit_report": json.loads(row.get("audit_report_json") or "{}"),
            "created_at": row["created_at"],
        }

    def restore_sop_version(self, execution_id: str, version_number: int) -> dict:
        run = self.state.get_run(execution_id)
        if not run:
            raise LookupError(f"Unknown execution_id '{execution_id}'")
        ver = self.get_sop_version(execution_id, version_number)
        chapters = ver["chapters"]
        scenario = json.loads(run["scenario_json"])
        sources = self.state.list_research_sources_as_registry_dicts(execution_id)
        history = self.state.list_source_verification_history(execution_id)
        val_row = self.state.get_validation_report(execution_id)
        claim_trace = json.loads(val_row.get("claim_traceability_json") or "[]") if val_row else []
        cit_warnings = json.loads(val_row.get("citation_warnings_json") or "[]") if val_row else []
        doc_row = self.state.get_document_by_execution(execution_id)
        new_label = f"restored-from-v{version_number}"

        saved = self.state.save_sop_version(
            execution_id=execution_id,
            project_id=run["project_id"],
            chapters=chapters,
            rubric_results=ver.get("rubric_results", []),
            audit_report=ver.get("audit_report", {}),
            avg_rubric_score=ver.get("avg_rubric_score", 0.0),
            validation_score=ver.get("validation_score", 0.0),
            label=new_label,
        )
        sdir = self.output_root / run["project_id"] / execution_id / "sop"
        bundle = export_sop_bundle(
            sdir,
            scenario,
            chapters,
            sources,
            validation_status=(doc_row or {}).get("validation_status", "VALIDATED"),
            version=f"v{saved['version_number']}-RESTORED",
            verification_history=history,
            claim_traceability=claim_trace,
            citation_warnings=cit_warnings,
        )
        ver_dir = self.output_root / run["project_id"] / execution_id / "versions"
        ver_dir.mkdir(parents=True, exist_ok=True)
        (ver_dir / f"v{saved['version_number']}_sop.json").write_text(json.dumps(saved, indent=2), encoding="utf-8")

        doc_id = (doc_row or {}).get("document_id") or f"doc-{execution_id}"
        title = (doc_row or {}).get("title") or scenario.get("sop_title") or execution_id
        self.state.save_document(
            {
                "document_id": doc_id,
                "execution_id": execution_id,
                "project_id": run["project_id"],
                "title": title,
                "version": f"v{saved['version_number']}-RESTORED",
                "format": (doc_row or {}).get("format", "all"),
                "md_path": str(bundle["markdown"]),
                "json_path": str(bundle["json"]),
                "pdf_path": str(bundle["pdf"]),
                "validation_status": (doc_row or {}).get("validation_status", "VALIDATED"),
                "summary": {"chapter_count": len(chapters), "source_count": len(sources)},
            }
        )
        return {
            "execution_id": execution_id,
            "restored_from": version_number,
            "new_version_number": saved["version_number"],
            "label": new_label,
            "message": f"Restored SOP data from v{version_number} as v{saved['version_number']}. Markdown, JSON, and PDF re-exported.",
        }

    def _active_provider_meta(self, cfg: dict) -> tuple[str, str, str, bool]:
        provider_name = "gemini" if cfg["provider"] == "openai" else cfg["provider"]
        if provider_name == "deepseek":
            provider_name = "openrouter"
        if provider_name == "openrouter":
            env_name = cfg["openrouter"].get("api_key_env", "OPENROUTER_API_KEY")
            model = cfg["openrouter"].get("model", "deepseek/deepseek-chat")
            configured = bool(os.environ.get(env_name))
        else:
            env_name = cfg["gemini"].get("api_key_env", "GEMINI_API_KEY")
            model = cfg["gemini"].get("model", "gemini-2.5-flash")
            configured = bool(os.environ.get(env_name) or (env_name == "GEMINI_API_KEY" and os.environ.get("GOOGLE_API_KEY")))
        return provider_name, model, env_name, configured

    def get_settings(self) -> SettingsResponse:
        cfg = self._effective_config()
        provider_name, model, env_name, configured = self._active_provider_meta(cfg)
        return SettingsResponse(
            provider=provider_name,
            model=model,
            api_key_env=env_name,
            api_key_configured=configured,
            mock_mode=bool(cfg.get("mock_mode", provider_name == "mock")),
            retry_max_attempts=int(cfg["retry"]["max_attempts"]),
            retry_backoff_seconds=float(cfg["retry"]["backoff_seconds"]),
            logging_level=cfg.get("logging_level", "INFO"),
            database_path=str(resolve_path(cfg["paths"]["db"])),
            qa_run_tests=bool(cfg["qa"]["run_tests"]),
        )

    def update_settings(self, req: SettingsUpdateRequest) -> SettingsResponse:
        updates = {k: v for k, v in req.model_dump().items() if v is not None}
        if updates:
            self.state.save_settings(updates)
        return self.get_settings()

    def test_provider_connection(self) -> ConnectionTestResponse:
        cfg = self._effective_config()
        provider_name, model, env_name, configured = self._active_provider_meta(cfg)
        if cfg.get("mock_mode", provider_name == "mock") or provider_name == "mock":
            return ConnectionTestResponse(
                ok=True,
                provider="mock",
                model="mock-deterministic-v1",
                api_key_env=env_name,
                api_key_configured=configured,
                message="Mock mode active: deterministic offline provider is ready.",
            )
        if not configured:
            return ConnectionTestResponse(
                ok=False,
                provider=provider_name,
                model=model,
                api_key_env=env_name,
                api_key_configured=False,
                message=f"Environment variable {env_name} is not set. Export {env_name} or enable Mock Mode.",
            )
        try:
            from providers.base import LLMRequest
            prov = create_provider(provider_name, cfg, model=model, mock_mode=False)
            resp = prov.complete(
                LLMRequest(
                    system="Reply with JSON {\"status\": \"ok\"}",
                    prompt="Ping",
                    tag="connection_test",
                )
            )
            label = "OpenRouter / DeepSeek" if provider_name == "openrouter" else "Gemini API"
            return ConnectionTestResponse(
                ok=True,
                provider=provider_name,
                model=resp.model,
                api_key_env=env_name,
                api_key_configured=True,
                message=f"Connected to {label} ({resp.model}).",
            )
        except Exception as e:
            label = "OpenRouter / DeepSeek" if provider_name == "openrouter" else "Gemini API"
            return ConnectionTestResponse(
                ok=False,
                provider=provider_name,
                model=model,
                api_key_env=env_name,
                api_key_configured=True,
                message=f"{label} check failed: {e}",
            )

    def get_health(self) -> HealthResponse:
        cfg = self._effective_config()
        provider_name, _, _, configured = self._active_provider_meta(cfg)
        db_ok = False
        try:
            db_ok = self.state.ping()
        except Exception:
            db_ok = False
        return HealthResponse(
            status="ok" if db_ok else "degraded",
            provider=provider_name,
            mock_mode=bool(cfg.get("mock_mode", provider_name == "mock")),
            database_ok=db_ok,
            api_key_configured=configured,
        )
