"""Comprehensive automated tests enforcing the Strict Citation Policy."""
from __future__ import annotations

import json
from pathlib import Path
import re
import zlib

from fastapi.testclient import TestClient
import pytest

from api.app import create_app, create_full_app
from config import ROOT
from generators.renderer import export_sop_bundle
from providers import MockProvider
from research.registry import (
    build_discovered_source,
    is_homepage_or_landing_url,
    load_registry,
    record_url_check,
    suggest_provision,
    verify_or_reject_source,
)
from schemas.errors import CitationPolicyError
from tests.helpers import make_manager, scenario, tmpdir
from ui.api_client import ApiClient
from validators.citation import validate_citations_and_claims


def _extract_pdf_text(pdf_path: Path) -> str:
    raw = pdf_path.read_bytes()
    chunks: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        data = m.group(1)
        try:
            chunks.append(zlib.decompress(data).decode("latin-1", "ignore"))
        except Exception:
            chunks.append(data.decode("latin-1", "ignore"))
    # Collapse literal PDF text operators `(text) Tj` / `[(t)(e)] TJ` into readable text
    joined = "\n".join(chunks)
    tokens = re.findall(r"\(([^()]*)\)", joined)
    return " ".join(tokens)


def test_existing_source_registry_entries_remain_unverified():
    sources = load_registry(ROOT / "research" / "source_registry.json")
    by_id = {s["source_id"]: s for s in sources}
    for sid in ("SRC-WHO-MHGAP", "SRC-WHO-PREVENT", "SRC-SAMHSA-CRISIS", "SRC-IN-MHCA2017"):
        assert sid in by_id
        assert by_id[sid]["status"] == "unverified"
        assert by_id[sid]["url_is_landing_page"] is True
        assert str(by_id[sid]["provision"]).startswith("TO_BE_CONFIRMED")


def test_1_newly_discovered_source_defaults_to_unverified():
    src = build_discovered_source(
        {
            "source_id": "SRC-NEW-WHO",
            "title": "WHO Mental Health Action Plan",
            "organization": "World Health Organization",
            "publication_date": "2021",
            "url": "https://www.who.int/publications/i/item/9789240031029",
            "source_type": "guidance",
            "jurisdiction": "international",
        },
        actor_type="ai_agent",
    )
    assert src["status"] == "unverified"
    assert src["reviewer_name"] is None
    assert src["verified_at"] is None
    assert "UNVERIFIED: requires human verification before reliance" in src["flags"]


def test_2_ai_agent_cannot_mark_source_as_verified():
    with pytest.raises(CitationPolicyError):
        build_discovered_source(
            {
                "source_id": "SRC-AI-CLAIM",
                "title": "Claimed Verified Source",
                "organization": "Example Org",
                "url": "https://example.org/doc.pdf",
                "provision": "Section 1",
                "source_type": "guidance",
                "status": "verified",
            },
            actor_type="ai_agent",
        )

    src = build_discovered_source(
        {
            "source_id": "SRC-AI-2",
            "title": "Test Doc",
            "organization": "Example Org",
            "url": "https://example.org/doc.pdf",
            "source_type": "guidance",
        },
        actor_type="ai_agent",
    )
    for actor in ("ai", "ai_agent", "llm", "pipeline", "system", "auto", "retry", "url_check"):
        with pytest.raises(CitationPolicyError):
            verify_or_reject_source(
                src,
                new_status="verified",
                reviewer_name="Automated Reviewer" if actor != "ai" else "ai",
                review_notes="Auto-checked",
                actor_type=actor,
                explicit_confirmation=True,
                provision="Section 2",
            )


def test_3_successful_url_check_does_not_change_verification_status():
    src = build_discovered_source(
        {
            "source_id": "SRC-URL-CHK",
            "title": "Guidance PDF",
            "organization": "WHO",
            "url": "https://www.who.int/publications/i/item/9789241549790",
            "source_type": "guidance",
        }
    )
    checked = record_url_check(src, accessible=True, http_status=200, detail="HTTP 200 OK")
    assert checked["status"] == "unverified"
    assert "ACCESSIBLE" in checked["url_check_status"]

    with tmpdir() as tmp:
        app = create_app(db_path=Path(tmp) / "u.db", output_root=Path(tmp) / "out")
        client = TestClient(app)
        pid = client.get("/api/projects").json()[0]["project_id"]
        eid = client.post("/api/pipeline/run", json={"project_id": pid, "require_human_approval": True}).json()["execution_id"]
        app.state.service.wait_for_execution(eid, timeout=20)

        chk_resp = client.post(
            f"/api/pipeline/{eid}/sources/SRC-WHO-MHGAP/url-check",
            json={"accessible": True, "http_status": 200, "detail": "Reachable"},
        )
        assert chk_resp.status_code == 200
        assert chk_resp.json()["verification_status"] == "unverified"


def test_4_homepage_url_does_not_count_as_verified_deep_document_url():
    assert is_homepage_or_landing_url("https://www.who.int") is True
    assert is_homepage_or_landing_url("https://www.who.int/") is True
    assert is_homepage_or_landing_url("https://www.samhsa.gov") is True
    assert is_homepage_or_landing_url("https://www.who.int/publications/i/item/9789241549790") is False

    sources = load_registry(ROOT / "research" / "source_registry.json")
    who = next(s for s in sources if s["source_id"] == "SRC-WHO-MHGAP")
    with pytest.raises(CitationPolicyError, match="homepage|landing"):
        verify_or_reject_source(
            who,
            new_status="verified",
            reviewer_name="Dr. Human Reviewer",
            review_notes="Attempting verify with homepage",
            actor_type="human",
            explicit_confirmation=True,
            provision="Module DEP, p. 19",
            url="https://www.who.int",
        )


def test_5_missing_exact_provision_keeps_source_unverified():
    sources = load_registry(ROOT / "research" / "source_registry.json")
    who = next(s for s in sources if s["source_id"] == "SRC-WHO-MHGAP")
    with pytest.raises(CitationPolicyError, match="provision"):
        verify_or_reject_source(
            who,
            new_status="verified",
            reviewer_name="Dr. Human Reviewer",
            review_notes="Missing provision",
            actor_type="human",
            explicit_confirmation=True,
            url="https://www.who.int/publications/i/item/9789241549790",
            url_is_landing_page=False,
            provision="TO_BE_CONFIRMED_BY_HUMAN_REVIEWER",
        )
    assert who["status"] == "unverified"


def test_6_ai_suggested_provision_remains_unverified():
    sources = load_registry(ROOT / "research" / "source_registry.json")
    who = next(s for s in sources if s["source_id"] == "SRC-WHO-MHGAP")
    with_suggestion = suggest_provision(who, "Module DEP / Self-harm & Suicide, pp. 131-140", actor_type="ai_agent")
    assert with_suggestion["status"] == "unverified"
    assert "requires human confirmation" in with_suggestion["suggested_provision"].lower()
    assert "SUGGESTED_PROVISION_ONLY" in " ".join(with_suggestion["flags"])

    # Cannot verify when only suggested_provision is populated and confirmed provision is still placeholder
    with pytest.raises(CitationPolicyError):
        verify_or_reject_source(
            with_suggestion,
            new_status="verified",
            reviewer_name="Dr. Human Reviewer",
            actor_type="human",
            explicit_confirmation=True,
            url="https://www.who.int/publications/i/item/9789241549790",
            url_is_landing_page=False,
        )


def test_7_and_8_only_authorised_human_can_confirm_and_records_identity_and_date():
    sources = load_registry(ROOT / "research" / "source_registry.json")
    who = next(s for s in sources if s["source_id"] == "SRC-WHO-MHGAP")
    legal = next(s for s in sources if s["source_id"] == "SRC-IN-MHCA2017")

    # Requires explicit confirmation
    with pytest.raises(CitationPolicyError, match="Explicit human confirmation"):
        verify_or_reject_source(
            who,
            new_status="verified",
            reviewer_name="Dr. A. Rahman",
            actor_type="human",
            explicit_confirmation=False,
            url="https://www.who.int/publications/i/item/9789241549790",
            url_is_landing_page=False,
            provision="Module SUI, pp. 131-140",
        )

    # Legal source requires human legal review confirmation
    with pytest.raises(CitationPolicyError, match="legal review"):
        verify_or_reject_source(
            legal,
            new_status="verified",
            reviewer_name="Adv. K. Menon",
            actor_type="human",
            explicit_confirmation=True,
            url="https://www.indiacode.nic.in/handle/123456789/2249",
            url_is_landing_page=False,
            provision="Section 21 & Section 115",
            legal_review_confirmed=False,
        )

    confirmed = verify_or_reject_source(
        who,
        new_status="verified",
        reviewer_name="Dr. A. Rahman, Safety Lead",
        review_notes="Opened WHO PDF and confirmed Module SUI guidance.",
        actor_type="human",
        explicit_confirmation=True,
        url="https://www.who.int/publications/i/item/9789241549790",
        url_is_landing_page=False,
        provision="Module SUI, pp. 131-140",
    )
    assert confirmed["status"] == "verified"
    assert confirmed["reviewer_name"] == "Dr. A. Rahman, Safety Lead"
    assert confirmed["verified_at"] is not None
    assert "confirmed Module SUI" in confirmed["review_notes"]


def test_9_rejected_sources_cannot_appear_as_verified():
    with tmpdir() as tmp:
        app = create_app(db_path=Path(tmp) / "rej.db", output_root=Path(tmp) / "out")
        client = TestClient(app)
        pid = client.get("/api/projects").json()[0]["project_id"]
        eid = client.post("/api/pipeline/run", json={"project_id": pid, "require_human_approval": True}).json()["execution_id"]
        app.state.service.wait_for_execution(eid, timeout=20)

        # Reject requires review notes
        bad = client.post(
            f"/api/pipeline/{eid}/sources/SRC-SAMHSA-CRISIS/verify",
            json={"status": "rejected", "reviewer_name": "Dr. A. Rahman", "review_notes": ""},
        )
        assert bad.status_code == 400

        rej = client.post(
            f"/api/pipeline/{eid}/sources/SRC-SAMHSA-CRISIS/verify",
            json={
                "status": "rejected",
                "reviewer_name": "Dr. A. Rahman",
                "review_notes": "Not applicable to target campus jurisdiction.",
            },
        )
        assert rej.status_code == 200
        assert rej.json()["source"]["verification_status"] == "rejected"

        # Rejected source cannot be cited for release without blocking
        sources = client.get(f"/api/pipeline/{eid}/sources").json()
        samhsa = next(s for s in sources if s["source_id"] == "SRC-SAMHSA-CRISIS")
        assert samhsa["verification_status"] == "rejected"
        assert samhsa["verification_status"] != "verified"

        # Resuming/completing when chapters cite a rejected source blocks release
        client.post(
            f"/api/pipeline/{eid}/approve",
            json={"reviewer": "Dr. A. Rahman", "comments": "Approve to verify release blocks rejected citation."},
        )
        app.state.service.wait_for_execution(eid, timeout=20)
        res = client.get(f"/api/pipeline/{eid}/results").json()
        assert res["status"] == "FAILED"
        assert res["release_report"]["release_approved"] is False
        assert any(
            c["name"] == "No rejected sources cited" and c["status"] == "FAIL"
            for c in res["release_report"]["checks"]
        )


def test_10_unverified_citations_remain_labelled_in_markdown_json_and_pdf_exports():
    with tmpdir() as tmp:
        mgr, state = make_manager(tmp, MockProvider())
        rep = mgr.run(scenario("s3_helpline.json"), run_id="exp-test", require_human_review=False)
        assert rep.status == "COMPLETED"

        sdir = Path(tmp) / "out" / scenario("s3_helpline.json")["scenario_id"] / "exp-test" / "sop"
        md_text = (sdir / "final_sop.md").read_text(encoding="utf-8")
        json_obj = json.loads((sdir / "final_sop.json").read_text(encoding="utf-8"))
        pdf_text = _extract_pdf_text(sdir / "final_sop.pdf")

        assert "UNVERIFIED" in md_text
        assert "not legal advice or clinical approval" in md_text.lower()
        assert "not legal advice or clinical approval" in json_obj["safety_notice"].lower()
        assert all(s["status"] == "unverified" for s in json_obj["sources_list"])
        assert all(
            st == "UNVERIFIED"
            for ch in json_obj["chapters"]
            for st in ch["citation_statuses"].values()
        )
        assert "verification_history" in json_obj
        assert "UNVERIFIED" in pdf_text
        assert "not legal advice or clinical approval" in pdf_text.lower()


def test_11_pipeline_retries_and_resumes_preserve_human_verification_decisions():
    with tmpdir() as tmp:
        # First fail during generation so we can verify a source before resuming
        broken = MockProvider(always_fail_tags={"generate_chapter"})
        mgr, state = make_manager(tmp, broken)
        rep = mgr.run(scenario(), run_id="preserve-1")
        assert rep.status == "FAILED"

        # Human verifies SRC-WHO-MHGAP in SQLite
        state.update_source_verification(
            "preserve-1",
            "SRC-WHO-MHGAP",
            new_status="verified",
            reviewer_name="Dr. Human Reviewer",
            review_notes="Confirmed WHO mhGAP Module SUI.",
            actor_type="human",
            explicit_confirmation=True,
            url="https://www.who.int/publications/i/item/9789241549790",
            url_is_landing_page=False,
            provision="Module SUI, pp. 131-140",
        )
        # Simulate a research save retry and transient provider failure during resume
        state.save_research_sources("preserve-1", load_registry(ROOT / "research" / "source_registry.json"), [])
        flaky_healthy = MockProvider(fail_first_n=1)
        mgr2, _ = make_manager(tmp, flaky_healthy, state=state)
        rep2 = mgr2.run(scenario(), run_id="preserve-1", resume=True)
        assert rep2.status == "COMPLETED"

        # Human decision must STILL be preserved in SQLite, audit history, and exported SOP
        sources = state.list_research_sources_as_registry_dicts("preserve-1")
        who = next(s for s in sources if s["source_id"] == "SRC-WHO-MHGAP")
        assert who["status"] == "verified"
        assert who["reviewer_name"] == "Dr. Human Reviewer"
        assert who["provision"] == "Module SUI, pp. 131-140"

        hist = state.list_source_verification_history("preserve-1", "SRC-WHO-MHGAP")
        assert any(h["new_status"] == "verified" and h["changed_by"] == "Dr. Human Reviewer" for h in hist)

        sop_json = json.loads(
            (Path(tmp) / "out" / scenario()["scenario_id"] / "preserve-1" / "sop" / "final_sop.json").read_text(
                encoding="utf-8"
            )
        )
        who_exported = next(s for s in sop_json["sources_list"] if s["source_id"] == "SRC-WHO-MHGAP")
        assert who_exported["status"] == "verified"
        assert who_exported["reviewer_name"] == "Dr. Human Reviewer"
        assert any(h["new_status"] == "verified" for h in sop_json["verification_history"])


def test_12_unsupported_claims_and_missing_citations_generate_validation_warnings():
    sources = load_registry(ROOT / "research" / "source_registry.json")
    chapters = [
        {
            "id": "triage",
            "title": "Triage",
            "purpose": "This procedure is legally required under Section 99 of the Act.",
            "steps": [{"step": "Escalate uncertainty.", "owner": "Lead", "human_approval_required": True}],
            "decision_table": [
                {"condition": "Unclear", "risk_level": "unknown", "action": "Escalate", "escalate_to": "Senior", "human_decision_required": True}
            ],
            "checklist": ["Record decision"],
            "references": [],  # missing citation!
            "claims": [
                {
                    "claim_id": "triage-C1",
                    "claim_text": "Unsourced factual claim",
                    "claim_type": "factual",
                    "source_ids": [],
                },
                {
                    "claim_id": "triage-L1",
                    "claim_text": "Legal duty asserted from guidance only",
                    "claim_type": "legal",
                    "source_ids": ["SRC-WHO-MHGAP"],
                },
                {
                    "claim_id": "triage-C2",
                    "claim_text": "Claim marked unsupported",
                    "claim_type": "guidance",
                    "source_ids": ["SRC-WHO-MHGAP"],
                    "supported": False,
                },
            ],
            "jurisdiction_placeholders": [],
            "human_review_required": True,
        }
    ]
    res = validate_citations_and_claims(chapters, sources)
    warnings_blob = "\n".join(res["warnings"])
    assert any("no source references" in e for e in res["errors"])
    assert "missing citations" in warnings_blob
    assert "unsupported claim" in warnings_blob.lower()
    assert "general guidance must not be presented as a legal obligation" in warnings_blob.lower()
    assert "assertive legal obligation language" in warnings_blob.lower()
    assert len(res["unverified_claims"]) == 3
    assert len(res["unsupported_claims"]) == 3


def test_gradio_ui_source_verification_workflow():
    from ui.app import build_ui

    with tmpdir() as tmp:
        app = create_full_app(db_path=Path(tmp) / "ui_cite.db", output_root=Path(tmp) / "out")
        api = ApiClient(app=app)
        pid = api.list_projects()[0]["project_id"]
        eid = api.run_pipeline({"project_id": pid, "require_human_approval": True})["execution_id"]
        app.state.service.wait_for_execution(eid, timeout=20)

        demo = build_ui(api)
        fns = {f.fn.__name__: f.fn for f in demo.fns.values() if f.fn}

        # Explicit confirmation checkbox must be checked
        msg_no_confirm = fns["_verify_source_btn"](
            eid,
            "SRC-WHO-MHGAP",
            "Dr. UI Reviewer",
            "Notes",
            False,  # explicit_confirm=False
            "https://www.who.int/publications/i/item/9789241549790",
            "Module SUI, p. 131",
            "Version 2.0",
            "international",
            "2016",
            True,
            False,
        )
        assert "explicit confirmation" in msg_no_confirm.lower()

        # Confirm with explicit check + direct URL + exact provision
        msg_ok = fns["_verify_source_btn"](
            eid,
            "SRC-WHO-MHGAP",
            "Dr. UI Reviewer",
            "Opened WHO document and confirmed.",
            True,
            "https://www.who.int/publications/i/item/9789241549790",
            "Module SUI, p. 131",
            "Version 2.0",
            "international",
            "2016",
            True,
            False,
        )
        assert "Saved" in msg_ok

        # _load_research reflects the verified source and reviewer info
        research_out = fns["_load_research"](eid, "SRC-WHO-MHGAP")
        assert "Dr. UI Reviewer" in research_out[1]
        assert "VERIFIED" in research_out[1]
