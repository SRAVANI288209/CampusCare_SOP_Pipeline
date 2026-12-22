"""Human approval, rejection, resume, and release blocking workflow tests."""
from pathlib import Path

from fastapi.testclient import TestClient

from api.app import create_app
from providers import MockProvider
from tests.helpers import make_manager, scenario, tmpdir


def test_human_rejection_blocks_release_and_prevents_resume():
    with tmpdir() as tmp:
        app = create_app(db_path=Path(tmp) / "hr.db", output_root=Path(tmp) / "out")
        client = TestClient(app)
        pid = client.get("/api/projects").json()[0]["project_id"]

        run = client.post("/api/pipeline/run", json={"project_id": pid, "require_human_approval": True})
        eid = run.json()["execution_id"]
        app.state.service.wait_for_execution(eid, timeout=20)

        rej = client.post(
            f"/api/pipeline/{eid}/reject",
            json={"reviewer": "Lead Clinician", "comments": "Escalation timeframe needs refinement."},
        )
        assert rej.status_code == 200
        assert rej.json()["pipeline_status"] == "REJECTED"

        st = client.get(f"/api/pipeline/{eid}/status").json()
        assert st["status"] == "REJECTED"
        assert st["human_review_status"] == "REJECTED"

        res = client.get(f"/api/pipeline/{eid}/results").json()
        assert res["release_report"]["release_approved"] is False

        # Cannot resume a rejected run directly
        assert client.post(f"/api/pipeline/{eid}/resume").status_code == 409


def test_release_blocked_when_human_approval_required_but_pending():
    with tmpdir() as tmp:
        mgr, state = make_manager(tmp, MockProvider())
        rep = mgr.run(scenario(), run_id="hr-gate", require_human_review=True)
        assert rep.status == "AWAITING_HUMAN_REVIEW"
        by = {t["task_id"]: t["state"] for t in rep.tasks}
        assert by["validation"] == "APPROVED"
        assert by["release"] == "PENDING"
        assert by["qa"] == "PENDING"

        # Approve in DB and resume
        state.set_human_review("hr-gate", "APPROVED", "Reviewer", "Looks good")
        rep2 = mgr.run(scenario(), run_id="hr-gate", resume=True, require_human_review=True)
        assert rep2.status == "COMPLETED"
        by2 = {t["task_id"]: t["state"] for t in rep2.tasks}
        assert by2["release"] == "APPROVED"
