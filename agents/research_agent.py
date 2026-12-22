import json
from pathlib import Path

from config import resolve_path
from research.registry import (
    build_discovered_source,
    flags_for,
    load_registry,
    normalize_source,
    suggest_provision,
)
from schemas.errors import CitationPolicyError, MalformedOutputError
from schemas.models import TaskSpec
from .base import BaseAgent


class ResearchAgent(BaseAgent):
    agent_id = "research_evidence"
    role = "Research and Evidence Agent"
    responsibilities = [
        "Load authoritative sources from the curated registry (never invents citations)",
        "Record title, organisation, date, version, jurisdiction, provision, and direct URL",
        "Keep every newly discovered source as 'unverified' until human confirmation",
        "Flag unverified, incomplete, homepage-only, or conflicting sources",
    ]
    output_schema = {
        "sources": "list[dict]",
        "classification": "dict",
        "flags": "list[dict]",
        "verified_count": "int",
    }

    def execute(self, task: TaskSpec, deps: dict):
        path = resolve_path(task.input_context.get("registry_path") or self.config["paths"]["registry"])
        sources = load_registry(path)

        # Preserve any existing human verification decisions persisted in SQLite (e.g., on resume)
        persisted = {
            s["source_id"]: normalize_source(s)
            for s in (task.input_context.get("persisted_sources") or [])
            if s.get("source_id")
        }
        merged_sources: list[dict] = []
        for s in sources:
            ps = persisted.get(s["source_id"])
            if ps and (ps.get("status") in ("verified", "rejected") or ps.get("reviewer_name")):
                merged_sources.append(ps)
            else:
                merged_sources.append(normalize_source(s))
        sources = merged_sources

        llm = self.ask_json(
            "research_summary",
            "Classify each source as recommendation_pending_verification, assumption, or verified_fact "
            "(only if already human-verified). Never invent sources, URLs, or provisions. Sources: "
            + "; ".join(f"{s['source_id']}: {s['title']}" for s in sources)
            + ". JSON key: classification (object mapping source_id to label).",
            {"classification": "dict"},
            {"source_ids": [s["source_id"] for s in sources]},
        )

        unknown = set(llm["classification"]) - {s["source_id"] for s in sources}
        if unknown:  # the LLM must not introduce unvalidated/fabricated sources in classification
            raise MalformedOutputError(f"LLM introduced unknown sources: {sorted(unknown)}")

        # If an optional discovered_sources list is passed in context/LLM, enforce strict policy
        for extra in llm.get("discovered_sources") or []:
            if not isinstance(extra, dict) or not extra.get("source_id"):
                raise MalformedOutputError("Invalid discovered_sources entry from LLM")
            discovered = build_discovered_source(extra, actor_type="ai_agent")
            if discovered["source_id"] not in {s["source_id"] for s in sources}:
                sources.append(discovered)

        # Optional AI-suggested provisions remain unverified suggestions only
        suggested_map = llm.get("suggested_provisions") or {}
        if isinstance(suggested_map, dict):
            for i, s in enumerate(sources):
                if s["source_id"] in suggested_map and suggested_map[s["source_id"]]:
                    sources[i] = suggest_provision(s, str(suggested_map[s["source_id"]]), actor_type="ai_agent")

        classification = dict(llm["classification"])
        flags, evidence = [], []
        by_id = {s["source_id"]: s for s in sources}
        for s in sources:
            sid = s["source_id"]
            # Enforce policy: AI cannot treat an unverified/rejected source as a verified_fact
            if s["status"] != "verified" and classification.get(sid) == "verified_fact":
                classification[sid] = "recommendation_pending_verification"
                flags.append(
                    {
                        "source_id": sid,
                        "flag": "AI_VERIFICATION_BLOCKED: AI classification cannot mark an unverified source as verified_fact",
                    }
                )
            if s["status"] == "verified" and not s.get("reviewer_name"):
                raise CitationPolicyError(f"Source '{sid}' marked verified without human reviewer identity.")

            for f in flags_for(s):
                flags.append({"source_id": sid, "flag": f})

            evidence.append(
                {
                    "source_id": sid,
                    "title": s["title"],
                    "organization": s["organization"],
                    "publication_year": s.get("publication_year"),
                    "publication_date": s.get("publication_date"),
                    "document_version": s.get("document_version"),
                    "jurisdiction": s.get("jurisdiction"),
                    "url": s.get("url"),
                    "url_is_landing_page": s.get("url_is_landing_page", False),
                    "provision": s.get("provision"),
                    "suggested_provision": s.get("suggested_provision"),
                    "related_claims": s.get("related_claims", []),
                    "status": s["status"],
                    "evidence_type": s.get("source_type", "guidance"),
                    "reviewer_name": s.get("reviewer_name"),
                    "verified_at": s.get("verified_at"),
                    "review_notes": s.get("review_notes"),
                }
            )

        verified = sum(1 for s in sources if s["status"] == "verified")
        payload = {
            "policy_notice": (
                "Strict Citation Policy: All AI-discovered or unverified sources remain 'unverified' until "
                "confirmed by an authorised human reviewer. AI-generated SOP content is not legal advice or clinical approval."
            ),
            "sources": [by_id[s["source_id"]] for s in sources],
            "classification": classification,
            "flags": flags,
            "verified_count": verified,
        }
        structured_dir = task.input_context.get("structured_dir")
        if structured_dir:
            res_dir = Path(structured_dir) / "research"
            res_dir.mkdir(parents=True, exist_ok=True)
            (res_dir / "source_registry.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return payload, evidence, {"source_count": len(sources), "flag_count": len(flags), "verified_count": verified}
