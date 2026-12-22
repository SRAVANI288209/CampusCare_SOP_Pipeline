"""FastAPI REST endpoint tests covering projects, async pipeline, human review, documents, and settings."""
import os
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from api.app import create_app
from tests.helpers import tmpdir


def _client(tmp):
    app = create_app(db_path=Path(tmp) / "api.db", output_root=Path(tmp) / "out")
    return app, TestClient(app)


def test_health_and_dashboard_summary():
    with tmpdir() as tmp:
        _, client = _client(tmp)
        h = client.get("/api/health")
        assert h.status_code == 200
        body = h.json()
        assert body["status"] == "ok"
        assert body["database_ok"] is True

        dash = client.get("/api/dashboard/summary")
        assert dash.status_code == 200
        assert dash.json()["total_projects"] == 3


def test_projects_crud_and_validation():
    with tmpdir() as tmp:
        _, client = _client(tmp)
        r = client.post(
            "/api/projects",
            json={
                "project_name": "Synthetic Helpline Unit",
                "sop_title": "Synthetic Helpline Crisis SOP",
                "organization_type": "Helpline",
                "jurisdiction": "UNSPECIFIED",
                "sop_scope": "Synthetic operational guidance for peer supporters.",
                "mock_mode": True,
                "synthetic": True,
            },
        )
        assert r.status_code == 201
        pid = r.json()["project_id"]

        listed = client.get("/api/projects")
        assert listed.status_code == 200
        assert any(p["project_id"] == pid for p in listed.json())

        fetched = client.get(f"/api/projects/{pid}")
        assert fetched.status_code == 200
        assert fetched.json()["sop_title"] == "Synthetic Helpline Crisis SOP"

        assert client.get("/api/projects/does-not-exist").status_code == 404

        # Reject non-synthetic
        bad_syn = client.post(
            "/api/projects",
            json={
                "project_name": "Real Clinic",
                "sop_title": "Real SOP",
                "organization_type": "Clinic",
                "synthetic": False,
            },
        )
        assert bad_syn.status_code == 422

        # Reject personal data
        bad_pii = client.post(
            "/api/projects",
            json={
                "project_name": "PII Org",
                "sop_title": "PII SOP",
                "organization_type": "Clinic",
                "sop_scope": "Contact person@example.com for help",
                "synthetic": True,
            },
        )
        assert bad_pii.status_code == 422


def test_async_pipeline_approve_and_document_downloads():
    with tmpdir() as tmp:
        app, client = _client(tmp)
        pid = client.get("/api/projects").json()[0]["project_id"]

        start = client.post(
            "/api/pipeline/run",
            json={"project_id": pid, "mock_mode": True, "require_human_approval": True, "run_tests": False},
        )
        assert start.status_code == 202
        eid = start.json()["execution_id"]

        app.state.service.wait_for_execution(eid, timeout=20)

        st = client.get(f"/api/pipeline/{eid}/status").json()
        assert st["status"] == "AWAITING_HUMAN_REVIEW"
        assert st["human_review_status"] == "PENDING"
        assert st["progress_percent"] == 66

        agents = client.get(f"/api/pipeline/{eid}/agents").json()
        assert len(agents) == 9
        assert any(a["task_id"] == "validation" and a["state"] == "APPROVED" for a in agents)

        logs = client.get(f"/api/pipeline/{eid}/logs").json()
        assert len(logs) > 0

        res = client.get(f"/api/pipeline/{eid}/results").json()
        assert len(res["research_sources"]) >= 4
        assert res["validation_report"]["passed"] is True
        assert res["validation_report"]["validation_score"] == 100.0
        doc_id = res["document"]["document_id"]

        # Approve human review -> finishes QA, documentation, release
        apr = client.post(
            f"/api/pipeline/{eid}/approve",
            json={"reviewer": "Dr. Safety Reviewer", "comments": "Verified for synthetic demo."},
        )
        assert apr.status_code == 200
        app.state.service.wait_for_execution(eid, timeout=20)

        st2 = client.get(f"/api/pipeline/{eid}/status").json()
        assert st2["status"] == "COMPLETED"
        assert st2["human_review_status"] == "APPROVED"
        assert st2["progress_percent"] == 100

        doc = client.get(f"/api/documents/{doc_id}").json()
        assert len(doc["chapters"]) == 8

        for fmt, expected_ct in (
            ("markdown", "text/markdown"),
            ("json", "application/json"),
            ("pdf", "application/pdf"),
        ):
            dl = client.get(f"/api/documents/{doc_id}/download?format={fmt}")
            assert dl.status_code == 200
            assert expected_ct in dl.headers["content-type"]
            assert len(dl.content) > 100

        # Verify structured outputs directory hierarchy (Section 9)
        structured = Path(tmp) / "out" / pid / eid
        assert (structured / "sop" / "final_sop.md").exists()
        assert (structured / "sop" / "final_sop.json").exists()
        assert (structured / "sop" / "final_sop.pdf").exists()
        assert (structured / "research" / "source_registry.json").exists()
        assert (structured / "validation" / "validation_report.json").exists()
        assert (structured / "qa" / "test_report.json").exists()
        assert (structured / "release" / "release_report.json").exists()
        assert (structured / "documentation" / "operator_manual.md").exists()


def test_settings_never_expose_api_key_secret():
    with tmpdir() as tmp:
        _, client = _client(tmp)
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "AIza-super-secret-value-12345"}):
            res = client.get("/api/settings")
            assert res.status_code == 200
            raw = res.text
            assert "AIza-super-secret-value-12345" not in raw
            assert res.json()["api_key_configured"] is True
            assert res.json()["api_key_env"] == "GEMINI_API_KEY"

            upd = client.put("/api/settings", json={"logging_level": "DEBUG", "retry_max_attempts": 4})
            assert upd.status_code == 200
            assert upd.json()["logging_level"] == "DEBUG"
            assert upd.json()["retry_max_attempts"] == 4
            assert "AIza-super-secret-value-12345" not in upd.text

            conn = client.post("/api/settings/test-connection")
            assert conn.status_code == 200
            assert conn.json()["ok"] is True
            assert "AIza-super-secret-value-12345" not in conn.text
