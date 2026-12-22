"""HTTP API client used by the Gradio UI to communicate with the FastAPI backend."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
from typing import Any

import httpx


class ApiClient:
    """Thin REST client wrapping FastAPI endpoints; contains zero business logic."""

    def __init__(self, base_url: str | None = None, app=None, timeout: float = 15.0):
        self.base_url = (base_url or os.environ.get("CRISIS_SOP_API_URL") or "http://127.0.0.1:8000").rstrip("/")
        if app is not None:
            from fastapi.testclient import TestClient
            self._client = TestClient(app)
        else:
            self._client = httpx.Client(base_url=self.base_url, timeout=timeout)

    def _req(self, method: str, path: str, **kwargs) -> Any:
        resp = self._client.request(method, path, **kwargs)
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except Exception:
                detail = resp.text
            raise RuntimeError(f"API {resp.status_code}: {detail}")
        return resp.json()

    def health(self) -> dict:
        return self._req("GET", "/api/health")

    def dashboard_summary(self) -> dict:
        return self._req("GET", "/api/dashboard/summary")

    def list_projects(self) -> list[dict]:
        return self._req("GET", "/api/projects")

    def create_project(self, payload: dict) -> dict:
        return self._req("POST", "/api/projects", json=payload)

    def get_project(self, project_id: str) -> dict:
        return self._req("GET", f"/api/projects/{project_id}")

    def list_sop_history(self, project_id: str | None = None, limit: int = 100) -> list[dict]:
        params: dict[str, Any] = {"limit": limit}
        if project_id:
            params["project_id"] = project_id
        return self._req("GET", "/api/sop-history", params=params)

    def run_pipeline(self, payload: dict) -> dict:
        return self._req("POST", "/api/pipeline/run", json=payload)

    def get_status(self, execution_id: str) -> dict:
        return self._req("GET", f"/api/pipeline/{execution_id}/status")

    def get_agents(self, execution_id: str) -> list[dict]:
        return self._req("GET", f"/api/pipeline/{execution_id}/agents")

    def get_logs(self, execution_id: str) -> list[dict]:
        return self._req("GET", f"/api/pipeline/{execution_id}/logs")

    def get_results(self, execution_id: str) -> dict:
        return self._req("GET", f"/api/pipeline/{execution_id}/results")

    def list_sources(self, execution_id: str) -> list[dict]:
        return self._req("GET", f"/api/pipeline/{execution_id}/sources")

    def get_source_history(self, execution_id: str) -> list[dict]:
        return self._req("GET", f"/api/pipeline/{execution_id}/sources/history")

    def verify_source(self, execution_id: str, source_id: str, payload: dict) -> dict:
        return self._req(
            "POST",
            f"/api/pipeline/{execution_id}/sources/{source_id}/verify",
            json=payload,
        )

    def check_source_url(self, execution_id: str, source_id: str, accessible: bool = True, http_status: int | None = None, detail: str = "") -> dict:
        return self._req(
            "POST",
            f"/api/pipeline/{execution_id}/sources/{source_id}/url-check",
            json={"accessible": accessible, "http_status": http_status, "detail": detail},
        )

    def approve_execution(self, execution_id: str, reviewer: str, comments: str) -> dict:
        return self._req(
            "POST",
            f"/api/pipeline/{execution_id}/approve",
            json={"reviewer": reviewer, "comments": comments},
        )

    def reject_execution(self, execution_id: str, reviewer: str, comments: str) -> dict:
        return self._req(
            "POST",
            f"/api/pipeline/{execution_id}/reject",
            json={"reviewer": reviewer, "comments": comments},
        )

    def resume_execution(self, execution_id: str) -> dict:
        return self._req("POST", f"/api/pipeline/{execution_id}/resume")

    def list_executions(self) -> list[dict]:
        return self._req("GET", "/api/executions")

    def get_document(self, document_id: str) -> dict:
        return self._req("GET", f"/api/documents/{document_id}")

    def download_document_to_temp(self, document_id: str, fmt: str = "markdown") -> str:
        resp = self._client.get(f"/api/documents/{document_id}/download", params={"format": fmt})
        if resp.status_code >= 400:
            raise RuntimeError(f"Download failed ({resp.status_code}): {resp.text}")
        ext = {"markdown": "md", "md": "md", "json": "json", "pdf": "pdf"}[fmt.lower()]
        tmp_dir = Path(tempfile.gettempdir()) / "crisis_sop_downloads"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        out_path = tmp_dir / f"{document_id}.{ext}"
        out_path.write_bytes(resp.content)
        return str(out_path)

    def download_execution_report_to_temp(self, execution_id: str) -> str:
        resp = self._client.get(f"/api/executions/{execution_id}/report")
        if resp.status_code >= 400:
            raise RuntimeError(f"Report download failed ({resp.status_code}): {resp.text}")
        tmp_dir = Path(tempfile.gettempdir()) / "crisis_sop_downloads"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        out_path = tmp_dir / f"{execution_id}_execution_report.json"
        out_path.write_bytes(resp.content)
        return str(out_path)

    def download_audit_report_to_temp(self, execution_id: str) -> str:
        resp = self._client.get(f"/api/executions/{execution_id}/audit")
        if resp.status_code >= 400:
            raise RuntimeError(f"Audit download failed ({resp.status_code}): {resp.text}")
        tmp_dir = Path(tempfile.gettempdir()) / "crisis_sop_downloads"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        out_path = tmp_dir / f"{execution_id}_audit.json"
        out_path.write_bytes(resp.content)
        return str(out_path)

    def list_sop_versions(self, execution_id: str) -> list[dict]:
        return self._req("GET", f"/api/pipeline/{execution_id}/versions")

    def restore_sop_version(self, execution_id: str, version_number: int) -> dict:
        return self._req("POST", f"/api/pipeline/{execution_id}/versions/{version_number}/restore")

    def get_settings(self) -> dict:
        return self._req("GET", "/api/settings")

    def update_settings(self, payload: dict) -> dict:
        return self._req("PUT", "/api/settings", json=payload)

    def test_connection(self) -> dict:
        return self._req("POST", "/api/settings/test-connection")

    def rag_status(self) -> dict:
        return self._req("GET", "/api/rag/status")

    def rag_search(self, query: str, top_k: int = 4, execution_id: str | None = None) -> dict:
        payload: dict[str, Any] = {"query": query, "top_k": top_k}
        if execution_id:
            payload["execution_id"] = execution_id
        return self._req("POST", "/api/rag/search", json=payload)
