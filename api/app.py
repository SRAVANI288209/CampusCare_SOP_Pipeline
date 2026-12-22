"""FastAPI REST backend for the Multi-Agent Mental Wellness Crisis Response SOP Pipeline."""
from __future__ import annotations

from pathlib import Path
from fastapi import FastAPI, HTTPException, Query, status
from fastapi.responses import FileResponse, JSONResponse

from api.service import PipelineService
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
    ConnectionTestResponse,
)
from schemas.errors import PipelineError


def create_app(
    config: dict | None = None,
    db_path: str | Path | None = None,
    output_root: str | Path | None = None,
    service: PipelineService | None = None,
) -> FastAPI:
    app = FastAPI(
        title="Crisis SOP Pipeline API",
        version="1.0.0",
        description="Multi-Agent Mental Wellness Crisis Response SOP Pipeline (synthetic scenarios only).",
    )
    svc = service or PipelineService(config=config, db_path=db_path, output_root=output_root)
    app.state.service = svc

    @app.exception_handler(PipelineError)
    async def pipeline_error_handler(_, exc: PipelineError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.get("/api/health", response_model=HealthResponse)
    def api_health():
        return svc.get_health()

    @app.get("/api/dashboard/summary", response_model=DashboardSummaryResponse)
    def api_dashboard_summary():
        return svc.get_dashboard_summary()

    @app.post("/api/projects", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
    def api_create_project(req: ProjectCreateRequest):
        return svc.create_project(req)

    @app.get("/api/projects", response_model=list[ProjectResponse])
    def api_list_projects():
        return svc.list_projects()

    @app.get("/api/projects/{project_id}", response_model=ProjectResponse)
    def api_get_project(project_id: str):
        proj = svc.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
        return proj

    @app.get("/api/sop-history", response_model=list[SopInputHistoryItem])
    def api_list_sop_history(project_id: str | None = Query(default=None), limit: int = Query(default=100, ge=1, le=500)):
        return svc.list_sop_input_history(project_id=project_id, limit=limit)

    @app.post("/api/pipeline/run", response_model=PipelineStartResponse, status_code=status.HTTP_202_ACCEPTED)
    def api_pipeline_run(req: PipelineRunRequest):
        try:
            return svc.start_pipeline(req)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.get("/api/executions")
    def api_list_executions():
        return svc.list_executions()

    @app.get("/api/executions/{execution_id}/report")
    def api_download_execution_report(execution_id: str):
        try:
            path = svc.get_execution_report_file(execution_id)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))
        return FileResponse(
            path,
            media_type="application/json",
            filename=f"{execution_id}_execution_report.json",
            headers={"Content-Disposition": f'attachment; filename="{execution_id}_execution_report.json"'},
        )

    @app.get("/api/executions/{execution_id}/audit")
    def api_download_audit_report(execution_id: str):
        try:
            path = svc.get_audit_report_file(execution_id)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))
        return FileResponse(
            path,
            media_type="application/json",
            filename=f"{execution_id}_audit.json",
            headers={"Content-Disposition": f'attachment; filename="{execution_id}_audit.json"'},
        )

    @app.get("/api/pipeline/{execution_id}/versions")
    def api_list_sop_versions(execution_id: str):
        try:
            return svc.list_sop_versions(execution_id)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/api/pipeline/{execution_id}/versions/{version_number}")
    def api_get_sop_version(execution_id: str, version_number: int):
        try:
            return svc.get_sop_version(execution_id, version_number)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/pipeline/{execution_id}/versions/{version_number}/restore")
    def api_restore_sop_version(execution_id: str, version_number: int):
        try:
            return svc.restore_sop_version(execution_id, version_number)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/api/pipeline/{execution_id}/status", response_model=PipelineStatusResponse)
    def api_pipeline_status(execution_id: str):
        st = svc.get_status(execution_id)
        if not st:
            raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found")
        return st

    @app.get("/api/pipeline/{execution_id}/agents", response_model=list[AgentStatusItem])
    def api_pipeline_agents(execution_id: str):
        agents = svc.get_agents(execution_id)
        if agents is None:
            raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found")
        return agents

    @app.get("/api/pipeline/{execution_id}/logs", response_model=list[ExecutionLogItem])
    def api_pipeline_logs(execution_id: str):
        logs = svc.get_logs(execution_id)
        if logs is None:
            raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found")
        return logs

    @app.get("/api/pipeline/{execution_id}/results", response_model=PipelineResultsResponse)
    def api_pipeline_results(execution_id: str):
        res = svc.get_results(execution_id)
        if not res:
            raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found")
        return res

    @app.get("/api/pipeline/{execution_id}/sources", response_model=list[ResearchSourceItem])
    def api_pipeline_sources(execution_id: str):
        sources = svc.list_sources(execution_id)
        if sources is None:
            raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found")
        return sources

    @app.get("/api/pipeline/{execution_id}/sources/history")
    def api_pipeline_source_history(execution_id: str):
        hist = svc.get_source_history(execution_id)
        if hist is None:
            raise HTTPException(status_code=404, detail=f"Execution '{execution_id}' not found")
        return hist

    @app.post("/api/pipeline/{execution_id}/sources/{source_id}/verify", response_model=SourceVerificationResponse)
    def api_pipeline_verify_source(execution_id: str, source_id: str, req: SourceVerificationRequest):
        try:
            return svc.review_source(execution_id, source_id, req)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/pipeline/{execution_id}/sources/{source_id}/url-check", response_model=ResearchSourceItem)
    def api_pipeline_check_source_url(execution_id: str, source_id: str, req: SourceUrlCheckRequest):
        try:
            return svc.check_source_url(execution_id, source_id, req)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/pipeline/{execution_id}/approve", response_model=HumanReviewResponse)
    def api_pipeline_approve(execution_id: str, req: HumanReviewRequest):
        try:
            return svc.approve_execution(execution_id, req)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e))

    @app.post("/api/pipeline/{execution_id}/reject", response_model=HumanReviewResponse)
    def api_pipeline_reject(execution_id: str, req: HumanReviewRequest):
        try:
            return svc.reject_execution(execution_id, req)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/pipeline/{execution_id}/resume", response_model=PipelineStartResponse, status_code=status.HTTP_202_ACCEPTED)
    def api_pipeline_resume(execution_id: str):
        try:
            return svc.resume_execution(execution_id)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e))

    @app.get("/api/documents/{document_id}", response_model=DocumentDetailResponse)
    def api_get_document(document_id: str):
        doc = svc.get_document(document_id)
        if not doc:
            raise HTTPException(status_code=404, detail=f"Document '{document_id}' not found")
        return doc

    @app.get("/api/documents/{document_id}/download")
    def api_download_document(document_id: str, format: str = Query(default="markdown", pattern="^(markdown|md|json|pdf)$")):
        try:
            path, media_type, filename = svc.get_document_file(document_id, format)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not path.exists():
            raise HTTPException(status_code=404, detail=f"File for format '{format}' does not exist yet")
        return FileResponse(
            path,
            media_type=media_type,
            filename=filename,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/rag/status")
    def api_rag_status():
        return svc.get_rag_status()

    @app.post("/api/rag/search", response_model=RagSearchResponse)
    def api_rag_search(req: RagSearchRequest):
        return svc.search_rag(req)

    @app.get("/api/settings", response_model=SettingsResponse)
    def api_get_settings():
        return svc.get_settings()

    @app.put("/api/settings", response_model=SettingsResponse)
    def api_update_settings(req: SettingsUpdateRequest):
        return svc.update_settings(req)

    @app.post("/api/settings/test-connection", response_model=ConnectionTestResponse)
    def api_test_connection():
        return svc.test_provider_connection()

    # Backward-compatible endpoints
    @app.get("/health")
    def legacy_health():
        h = svc.get_health()
        return {"status": h.status, "provider": h.provider}

    @app.get("/runs")
    def legacy_runs():
        return svc.list_executions()

    @app.get("/runs/{run_id}/transcripts")
    def legacy_transcripts(run_id: str):
        return svc.state.list_transcripts(run_id)

    return app


def create_full_app(
    config: dict | None = None,
    db_path: str | Path | None = None,
    output_root: str | Path | None = None,
):
    """Create FastAPI app with the Gradio dashboard mounted at '/'."""
    from ui.app import mount_ui

    fastapi_app = create_app(config=config, db_path=db_path, output_root=output_root)
    return mount_ui(fastapi_app, path="/")
