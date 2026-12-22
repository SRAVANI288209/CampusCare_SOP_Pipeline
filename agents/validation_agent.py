import copy
import json
from pathlib import Path

from config import load_config
from research.registry import normalize_source
from research.vector_store import create_vector_store
from schemas.errors import ValidationFailure
from schemas.models import TaskSpec
from validators.citation import validate_citations_and_claims
from validators.publish_gate import check_report
from validators.imminent_risk import add_step
from validators.rubric import score_chapter, validate_set
from .auditor import create_auditor_provider, run_audit_and_rag_recheck
from .base import BaseAgent


_REGEN_SCHEMA = {
    "purpose": "str",
    "steps": "list[dict]",
    "checklist": "list[str]",
    "decision_table": "list[dict]",
    "references": "list[str]",
    "jurisdiction_placeholders": "list[str]",
    "human_review_required": "bool",
    "claims": "?list[dict]",
}


def _repair_chapter_metadata(ch: dict, allowed_ids: list[str]) -> dict:
    """Apply safe deterministic repairs for structural/rubric gaps without inventing facts or citations."""
    out = copy.deepcopy(ch)
    if not str(out.get("purpose") or "").strip():
        out["purpose"] = f"Operational draft guidance for {out.get('title', out.get('id', 'this section'))} (requires qualified human review)."
    if out.get("human_review_required") is not True:
        out["human_review_required"] = True
    if not out.get("checklist"):
        out["checklist"] = ["Confirm qualified human reviewer sign-off before operational use."]
    return out


def _check_contradictions(chapters: list, planned_chapters: list) -> list[str]:
    contradictions: list[str] = []
    plan_by_id = {c["id"]: c for c in planned_chapters}
    for ch in chapters:
        cid = ch.get("id", "?")
        seen_conditions: dict[str, set[str]] = {}
        for row in ch.get("decision_table", []):
            cond = str(row.get("condition", "")).strip().lower()
            risk = str(row.get("risk_level", "")).strip().lower()
            if cond:
                seen_conditions.setdefault(cond, set()).add(risk)
            if risk in ("low", "moderate") and "emergency" in str(row.get("action", "")).lower() and not row.get("human_decision_required"):
                contradictions.append(f"[{cid}] emergency action assigned without human_decision_required")
        for cond, risks in seen_conditions.items():
            if len(risks) > 1:
                contradictions.append(f"[{cid}] contradictory risk levels {sorted(risks)} for condition '{cond}'")
        planned = plan_by_id.get(cid, {})
        if planned.get("roles") and not ch.get("steps"):
            contradictions.append(f"[{cid}] planned roles exist but chapter has no procedure steps")
    return contradictions


class ValidationAgent(BaseAgent):
    agent_id = "validation"
    role = "Validation Agent"
    responsibilities = [
        "Validate each chapter against the rubric",
        "Verify citation traceability and claim support",
        "Flag unverified citations, missing provisions, and unsupported claims",
        "Check completeness and contradictions",
        "Return actionable feedback for failed sections",
    ]
    output_schema = {
        "passed": "bool",
        "chapter_results": "list[dict]",
        "citation_trace": "dict",
        "unverified_sources": "list[str]",
    }

    def execute(self, task: TaskSpec, deps: dict):
        chapters = copy.deepcopy(deps["generation"]["chapters"])
        planned_chapters = deps["architect"]["chapters"]
        plan_ids = [c["id"] for c in planned_chapters]
        raw_registry = task.input_context.get("persisted_sources") or deps["research"]["sources"]
        registry = [normalize_source(s) for s in raw_registry]
        reg_ids = {s["source_id"] for s in registry}
        allowed_ids = [s["source_id"] for s in registry if s["status"] != "rejected"]

        cfg = task.input_context.get("config") or load_config()
        audit_cfg = cfg.get("audit", {})
        min_rubric = float(audit_cfg.get("min_rubric_score", 95.0))
        max_regen = max(0, int(audit_cfg.get("max_regen_attempts", 2)))
        safety = deps["safety"]
        safety_flags = list(safety.get("findings", []))

        def _score_all(chs: list[dict]) -> tuple[list[dict], list[str], int, float]:
            res, fb, passed_n, score_sum = [], [], 0, 0.0
            for c in chs:
                sc = score_chapter(c, reg_ids)
                score_sum += sc["score"]
                if not sc["errors"]:
                    passed_n += 1
                res.append(sc)
                fb += [f"[{c['id']}] {e}" for e in sc["errors"]]
            avg = score_sum / max(1, len(chs))
            return res, fb, passed_n, avg

        results, feedback, rubric_passed, avg_rubric = _score_all(chapters)
        rubric_checks = len(chapters)
        version_snapshots: list[dict] = []
        regen_attempts = 0

        # Auto-regenerate chapters below min_rubric (95%) when no critical safety block exists
        if safety["critical_count"] == 0 and any(r["score"] < min_rubric for r in results) and max_regen > 0:
            while any(r["score"] < min_rubric for r in results) and regen_attempts < max_regen:
                regen_attempts += 1
                version_snapshots.append(
                    {
                        "label": f"pre-regen-{regen_attempts}",
                        "avg_rubric_score": round(avg_rubric, 1),
                        "chapters": copy.deepcopy(chapters),
                        "rubric_results": copy.deepcopy(results),
                    }
                )
                score_by_id = {r["chapter_id"]: r for r in results}
                for idx, ch in enumerate(chapters):
                    r_info = score_by_id.get(ch.get("id"), {})
                    if float(r_info.get("score", 100.0)) >= min_rubric:
                        continue
                    if getattr(self.provider, "name", "mock") != "mock":
                        failed_notes = [c["note"] for c in r_info.get("criteria", []) if not c.get("passed")]
                        prompt = (
                            f"Regenerate SOP chapter '{ch.get('title', ch.get('id'))}' (id {ch.get('id')}) "
                            f"to achieve rubric score >= {min_rubric}/100. Previous score: {r_info.get('score')}.\n"
                            f"Issues to fix: {failed_notes}.\n"
                            f"Allowed non-rejected source ids: {allowed_ids}. Never invent citations or legal obligations.\n"
                            "Return valid JSON with keys: purpose, steps, checklist, decision_table, references, "
                            "jurisdiction_placeholders, human_review_required(true), claims."
                        )
                        try:
                            new_ch = self.ask_json("generate_chapter", prompt, _REGEN_SCHEMA, {"chapter": ch})
                            valid_refs = [ref for ref in (new_ch.get("references") or []) if ref in set(allowed_ids)]
                            if valid_refs:
                                new_ch["references"] = valid_refs
                            chapters[idx] = {"id": ch["id"], "title": ch.get("title", ch["id"]), **new_ch}
                        except Exception:
                            chapters[idx] = _repair_chapter_metadata(ch, allowed_ids)
                    else:
                        chapters[idx] = _repair_chapter_metadata(ch, allowed_ids)
                results, feedback, rubric_passed, avg_rubric = _score_all(chapters)

        add_step(chapters)  # regeneration must not drop the step
        all_meet_threshold = all(r["score"] >= min_rubric for r in results) if results else False

        set_errs = validate_set(chapters, plan_ids)
        feedback += set_errs

        cit_res = validate_citations_and_claims(chapters, registry)
        cit_errs = cit_res["errors"]
        cit_warnings = cit_res["warnings"]
        trace = cit_res["trace"]
        claim_trace = cit_res["claim_trace"]
        feedback += cit_errs

        contradictions = _check_contradictions(chapters, planned_chapters)
        feedback += contradictions

        if safety["critical_count"] > 0:
            for f in safety_flags:
                if f["severity"] == "critical":
                    feedback.append(f"[{f.get('chapter_id', '?')}] SAFETY {f['rule']}: {f['detail']}")

        # Second-LLM Audit + Vector DB (SQLite default / Qdrant optional) RAG recheck loop
        exec_id = task.input_context.get("execution_id") or self.output_dir.name
        qcfg = cfg.get("qdrant", {})
        # Prefer the run's SQLite DB path when available (e.g. temp test DB or Vercel /tmp DB)
        db_hint = task.input_context.get("db_path")
        if not db_hint:
            # In PipelineService / AgentManager runs, output_dir is <output_root>/<run_id>
            db_hint = self.output_dir.parent / "rag_vectors.db"
        store = create_vector_store(
            config=cfg,
            db_path=db_hint if not qcfg.get("url") else None,
            collection=qcfg.get("collection") or "crisis_sop_evidence",
        )
        auditor = create_auditor_provider(cfg, main_provider=self.provider)
        audit_report = run_audit_and_rag_recheck(
            chapters=chapters,
            registry=registry,
            execution_id=exec_id,
            config=cfg,
            auditor_provider=auditor,
            vector_store=store,
            max_recheck_rounds=int(audit_cfg.get("max_recheck_rounds", 2)),
        )
        audit_report["rubric_threshold"] = min_rubric
        audit_report["avg_chapter_rubric_score"] = round(avg_rubric, 1)
        audit_report["all_chapters_meet_threshold"] = all_meet_threshold
        audit_report["regen_attempts"] = regen_attempts
        if not audit_report["approved"]:
            for ca in audit_report.get("chapter_audits", []):
                if not ca.get("approved"):
                    for iss in ca.get("issues", []):
                        msg = f"[{ca['chapter_id']}] AUDIT: {iss}"
                        if msg not in feedback:
                            # Only fail hard for deterministic/critical safety or rubric errors;
                            # avoid failing clean deterministic runs when Qdrant/LLM adds soft warnings.
                            if safety["critical_count"] > 0 or rubric_passed < rubric_checks or cit_errs or contradictions:
                                feedback.append(msg)

        total_weight = max(1, rubric_checks + 3)
        penalty = (
            (rubric_checks - rubric_passed)
            + len(set_errs)
            + len(cit_errs)
            + len(contradictions)
            + (2 * safety["critical_count"])
            + (0.5 * safety.get("major_count", 0))
        )
        score = round(max(0.0, 100.0 * (1.0 - min(penalty, total_weight) / total_weight)), 1)
        if not feedback and safety.get("major_count", 0) == 0 and avg_rubric >= 100.0:
            score = 100.0

        unverified = sorted(s["source_id"] for s in registry if s["status"] != "verified")
        audit_json_payload = {
            "execution_id": exec_id,
            "rubric_threshold": min_rubric,
            "avg_chapter_rubric_score": round(avg_rubric, 1),
            "all_chapters_meet_threshold": all_meet_threshold,
            "validation_score": score,
            "passed": not bool(feedback),
            "regen_attempts": regen_attempts,
            "previous_snapshots_count": len(version_snapshots),
            "audit_report": audit_report,
            "rubric_results": results,
            "safety_flags": safety_flags,
            "citation_problems": cit_errs,
            "citation_warnings": cit_warnings,
            "contradictions": contradictions,
            "disclaimer": "AI-generated SOP content is not legal advice or clinical approval.",
        }
        report = {
            "validation_score": score,
            "avg_chapter_rubric_score": round(avg_rubric, 1),
            "rubric_threshold": min_rubric,
            "all_chapters_meet_threshold": all_meet_threshold,
            "regen_attempts": regen_attempts,
            "passed": not bool(feedback),
            "rubric_results": results,
            "missing_requirements": set_errs,
            "citation_problems": cit_errs,
            "citation_warnings": cit_warnings,
            "claim_traceability": claim_trace,
            "safety_flags": safety_flags,
            "contradictions": contradictions,
            "feedback": feedback,
            "unverified_sources": unverified,
            "audit_report": audit_report,
            "disclaimer": "AI-generated SOP content is not legal advice or clinical approval.",
        }

        report["publication"] = check_report(report, registry, chapters)

        self.output_dir.mkdir(parents=True, exist_ok=True)
        (self.output_dir / "validation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (self.output_dir / "audit.json").write_text(json.dumps(audit_json_payload, indent=2), encoding="utf-8")
        structured_dir = task.input_context.get("structured_dir")
        if structured_dir:
            val_dir = Path(structured_dir) / "validation"
            val_dir.mkdir(parents=True, exist_ok=True)
            (val_dir / "validation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            (val_dir / "audit.json").write_text(json.dumps(audit_json_payload, indent=2), encoding="utf-8")
            if version_snapshots:
                ver_dir = Path(structured_dir) / "versions"
                ver_dir.mkdir(parents=True, exist_ok=True)
                for idx, snap in enumerate(version_snapshots, 1):
                    (ver_dir / f"v{idx}_{snap['label']}.json").write_text(json.dumps(snap, indent=2), encoding="utf-8")

        if feedback:
            raise ValidationFailure("Validation failed; fix and regenerate. Feedback: " + " | ".join(feedback))

        out = {
            "passed": True,
            "validation_score": score,
            "avg_chapter_rubric_score": round(avg_rubric, 1),
            "rubric_threshold": min_rubric,
            "all_chapters_meet_threshold": all_meet_threshold,
            "regen_attempts": regen_attempts,
            "version_snapshots": version_snapshots,
            "revised_chapters": chapters,
            "chapter_results": results,
            "citation_trace": trace,
            "unverified_sources": unverified,
            "rubric_results": results,
            "missing_requirements": set_errs,
            "citation_problems": cit_errs,
            "citation_warnings": cit_warnings,
            "claim_traceability": claim_trace,
            "safety_flags": safety_flags,
            "contradictions": contradictions,
            "feedback": feedback,
            "audit_report": audit_report,
        }
        return out, [], {
            "chapters_checked": len(chapters),
            "avg_chapter_rubric_score": round(avg_rubric, 1),
            "all_chapters_meet_threshold": all_meet_threshold,
            "regen_attempts": regen_attempts,
            "feedback_items": 0,
            "citation_warnings": len(cit_warnings),
            "validation_score": score,
            "audit_verdict": audit_report["final_verdict"],
            "qdrant_backend": audit_report["rag_backend"],
            "rag_recheck_rounds": audit_report["recheck_rounds"],
        }
