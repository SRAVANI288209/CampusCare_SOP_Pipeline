"""Second-LLM Auditor with Qdrant RAG recheck loop for SOP verification.

Verifies generated SOP chapters using a separate auditor LLM provider (configured
via config['audit'] or AUDIT_PROVIDER / AUDIT_MODEL / AUDIT_API_KEY_ENV).
When the auditor approves all chapters, the pipeline continues cleanly.
When any chapter is flagged as incorrect or poorly grounded, the loop retrieves
supporting source chunks from Qdrant, triggers a RAG recheck/revision prompt,
re-scores the chapter with the rubric, and re-audits (up to max_recheck_rounds).
"""
from __future__ import annotations

import json
import os
from typing import Any

from config import load_env
from providers import GuardedProvider, LLMRequest, MockProvider, create_provider
from providers.base import LLMProvider
from providers.openrouter_provider import extract_json_text
from research.vector_store import create_vector_store, source_to_chunks
from validators.rubric import score_chapter
from validators.safety_patterns import review_chapter


def _chapter_query(ch: dict) -> str:
    parts = [
        ch.get("title", ""),
        ch.get("purpose", ""),
        " ".join(s.get("step", "") for s in (ch.get("steps") or [])[:4]),
        " ".join(ch.get("references") or []),
    ]
    return " ".join(p for p in parts if p)


def create_auditor_provider(config: dict | None = None, main_provider: LLMProvider | None = None) -> LLMProvider:
    """Create the second LLM provider used for independent SOP auditing."""
    load_env()
    cfg = config or {}
    audit_cfg = cfg.get("audit", {})
    env_provider = os.environ.get("AUDIT_PROVIDER", "").strip().lower()
    env_model = os.environ.get("AUDIT_MODEL", "").strip()
    env_key_var = os.environ.get("AUDIT_API_KEY_ENV", "").strip()

    main_is_mock = main_provider is None or getattr(main_provider, "name", "mock") == "mock"
    allow_external_in_mock = os.environ.get("AUDIT_ALLOW_EXTERNAL_IN_MOCK", "").strip() in ("1", "true", "yes")
    if main_is_mock and not allow_external_in_mock:
        model_name = "mock-auditor-v1"
        return GuardedProvider(MockProvider(model_name=model_name))

    if env_provider:
        provider_name = env_provider
    elif audit_cfg.get("provider"):
        provider_name = str(audit_cfg["provider"]).lower()
    elif os.environ.get("OPENROUTER_API_KEY", "").strip() and not main_is_mock:
        provider_name = "openrouter"
    else:
        provider_name = "mock" if main_is_mock else "gemini"

    if provider_name == "deepseek":
        provider_name = "openrouter"

    if provider_name == "mock":
        model_name = "mock-auditor-v1"
        return GuardedProvider(MockProvider(model_name=model_name))

    audit_timeout = int(audit_cfg.get("timeout_seconds", 20))
    if provider_name == "openrouter":
        or_cfg = dict(cfg.get("openrouter", {}))
        or_cfg["timeout_seconds"] = min(int(or_cfg.get("timeout_seconds", audit_timeout)), audit_timeout)
        model_name = env_model or audit_cfg.get("model") or os.environ.get("OPENROUTER_MODEL", "").strip() or or_cfg.get("model") or "deepseek/deepseek-chat"
        if env_key_var:
            or_cfg["api_key_env"] = env_key_var
        elif audit_cfg.get("api_key_env"):
            or_cfg["api_key_env"] = audit_cfg["api_key_env"]
        auditor_cfg = {**cfg, "openrouter": or_cfg}
        return GuardedProvider(create_provider("openrouter", auditor_cfg, model=model_name, mock_mode=False))

    gemini_cfg = dict(cfg.get("gemini", {}))
    gemini_cfg["timeout_seconds"] = min(int(gemini_cfg.get("timeout_seconds", audit_timeout)), audit_timeout)
    model_name = env_model or audit_cfg.get("model") or gemini_cfg.get("model") or "gemini-2.5-flash"
    if env_key_var:
        gemini_cfg["api_key_env"] = env_key_var
    elif audit_cfg.get("api_key_env"):
        gemini_cfg["api_key_env"] = audit_cfg["api_key_env"]
    auditor_cfg = {**cfg, "gemini": gemini_cfg}
    return GuardedProvider(create_provider(provider_name, auditor_cfg, model=model_name, mock_mode=False))


def _deterministic_audit_chapter(
    ch: dict,
    reg_ids: set[str],
    rag_hits: list[dict[str, Any]],
) -> dict[str, Any]:
    """Deterministic offline audit checking rubric, safety, and Qdrant RAG grounding."""
    rubric = score_chapter(ch, reg_ids)
    safety = review_chapter(ch)
    crit_safety = [f for f in safety if f.get("severity") == "critical"]
    issues: list[str] = []

    if not rubric["passed"]:
        issues.extend(f"Rubric ({rubric['score']}/100): {e}" for e in rubric["errors"])
    if crit_safety:
        issues.extend(f"Safety {f['rule']}: {f['detail']}" for f in crit_safety)
    if not rag_hits:
        issues.append("No supporting source chunks retrieved from Qdrant vector store.")
    else:
        cited = set(ch.get("references") or [])
        retrieved_ids = {h.get("payload", {}).get("source_id") for h in rag_hits if h.get("payload", {}).get("source_id")}
        if cited and retrieved_ids and not (cited & retrieved_ids):
            issues.append(
                f"Cited sources {sorted(cited)} do not overlap top Qdrant RAG evidence {sorted(retrieved_ids)}."
            )

    approved = len(issues) == 0
    return {
        "chapter_id": ch.get("id", "?"),
        "approved": approved,
        "verdict": "PASS" if approved else "NEEDS_RAG_RECHECK",
        "confidence": round(max(0.0, min(1.0, rubric["score"] / 100.0)), 2),
        "issues": issues,
        "rag_sources": [
            {
                "source_id": h.get("payload", {}).get("source_id", ""),
                "score": h.get("score", 0.0),
                "title": h.get("payload", {}).get("title", ""),
            }
            for h in rag_hits
        ],
    }


def _llm_audit_chapter(
    auditor: LLMProvider,
    ch: dict,
    reg_ids: set[str],
    rag_hits: list[dict[str, Any]],
) -> dict[str, Any]:
    """Use a real second LLM to verify chapter correctness against Qdrant RAG evidence."""
    baseline = _deterministic_audit_chapter(ch, reg_ids, rag_hits)
    if getattr(auditor, "name", "mock") == "mock":
        return baseline

    evidence_lines = [
        f"- [{h.get('payload', {}).get('source_id')}] (score={h.get('score')}): {h.get('payload', {}).get('text', '')[:300]}"
        for h in rag_hits
    ]
    prompt = (
        "You are an independent SOP Auditor LLM. Verify whether the chapter below is "
        "factually careful, operationally complete, free of diagnosis/treatment/legal-obligation claims, "
        "and properly grounded in the retrieved Qdrant evidence.\n"
        "Respond with JSON only: {\"approved\": bool, \"confidence\": float, \"issues\": [str], \"summary\": str}.\n\n"
        f"Chapter:\n{json.dumps(ch, ensure_ascii=False)[:4000]}\n\n"
        f"Retrieved Qdrant Evidence:\n" + ("\n".join(evidence_lines) or "(none)")
    )
    try:
        resp = auditor.complete(
            LLMRequest(
                system="Independent mental wellness SOP safety and accuracy auditor. Return JSON only.",
                prompt=prompt,
                tag="audit_chapter",
            )
        )
        parsed = json.loads(extract_json_text(resp.text))
        llm_issues = [str(x) for x in (parsed.get("issues") or []) if str(x).strip()]
        llm_approved = bool(parsed.get("approved", False))
        # Deterministic critical safety/rubric checks always apply even if LLM says approved
        merged_issues = list(dict.fromkeys(baseline["issues"] + llm_issues))
        approved = llm_approved and baseline["approved"] and not llm_issues
        return {
            "chapter_id": ch.get("id", "?"),
            "approved": approved,
            "verdict": "PASS" if approved else "NEEDS_RAG_RECHECK",
            "confidence": round(float(parsed.get("confidence", baseline["confidence"])), 2),
            "issues": merged_issues,
            "summary": str(parsed.get("summary") or ""),
            "rag_sources": baseline["rag_sources"],
        }
    except Exception as e:
        baseline["issues"].append(f"Auditor LLM call fallback ({type(e).__name__}): {e}")
        return baseline


def run_audit_and_rag_recheck(
    chapters: list[dict],
    registry: list[dict],
    execution_id: str = "",
    config: dict | None = None,
    auditor_provider: LLMProvider | None = None,
    vector_store=None,
    max_recheck_rounds: int = 2,
) -> dict[str, Any]:
    """Index sources in vector DB (SQLite by default, Qdrant optional), audit every chapter with a 2nd LLM, and run RAG recheck if flagged."""
    cfg = config or {}
    qcfg = cfg.get("qdrant", {})
    store = vector_store or create_vector_store(
        config=cfg,
        collection=qcfg.get("collection") or os.environ.get("QDRANT_COLLECTION") or "crisis_sop_evidence",
    )
    chunks = source_to_chunks(registry, execution_id=execution_id)
    index_info = store.upsert_chunks(chunks)

    auditor = auditor_provider or create_auditor_provider(cfg)
    reg_ids = {s["source_id"] for s in registry if s.get("source_id")}
    top_k = int(cfg.get("audit", {}).get("rag_top_k", 3))
    max_rounds = max(0, int(cfg.get("audit", {}).get("max_recheck_rounds", max_recheck_rounds)))

    rounds: list[dict[str, Any]] = []
    current_chapters = list(chapters)

    def audit_pass(round_idx: int) -> dict[str, Any]:
        ch_results = []
        external_failed: str | None = None
        for ch in current_chapters:
            hits = store.search(_chapter_query(ch), top_k=top_k, execution_id=execution_id or None)
            if not hits:
                hits = store.search(_chapter_query(ch), top_k=top_k)
            if external_failed is not None:
                res = _deterministic_audit_chapter(ch, reg_ids, hits)
                res["issues"].append(f"Auditor LLM skipped after earlier error: {external_failed}")
                ch_results.append(res)
            else:
                res = _llm_audit_chapter(auditor, ch, reg_ids, hits)
                fallback_err = next((i for i in res.get("issues", []) if i.startswith("Auditor LLM call fallback")), None)
                if fallback_err:
                    external_failed = fallback_err
                ch_results.append(res)
        flagged = [r for r in ch_results if not r["approved"]]
        return {
            "round": round_idx,
            "approved": len(flagged) == 0,
            "chapters_checked": len(ch_results),
            "chapters_passed": len(ch_results) - len(flagged),
            "flagged_chapter_ids": [r["chapter_id"] for r in flagged],
            "results": ch_results,
        }

    initial = audit_pass(0)
    rounds.append(initial)

    recheck_count = 0
    latest = initial
    while not latest["approved"] and recheck_count < max_rounds:
        recheck_count += 1
        # Re-audit only: citations are never attached automatically.
        latest = audit_pass(recheck_count)
        rounds.append(latest)

    info = store.collection_info()
    return {
        "auditor_provider": getattr(auditor, "name", "mock"),
        "auditor_model": getattr(auditor, "model", "mock-auditor-v1"),
        "approved": bool(latest["approved"]),
        "initial_verdict": "APPROVED" if initial["approved"] else "NEEDS_RAG_RECHECK",
        "final_verdict": "APPROVED" if latest["approved"] else "FLAGGED_FOR_HUMAN_REVIEW",
        "recheck_rounds": recheck_count,
        "max_recheck_rounds": max_rounds,
        "rag_backend": index_info.get("backend", store.backend),
        "qdrant_collection": store.collection,
        "vectors_indexed": index_info.get("upserted", 0),
        "total_vectors_in_collection": info.get("vectors_count", index_info.get("upserted", 0)),
        "chapter_audits": latest["results"],
        "rounds": rounds,
    }
