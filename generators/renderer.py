"""Jinja2-based SOP rendering and structured Markdown/JSON/PDF export."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from research.registry import normalize_source
from .pdf_export import export_sop_pdf

_env = Environment(
    loader=FileSystemLoader(str(Path(__file__).parent / "templates")),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
    autoescape=False,
)


def render_chapter(ch: dict, number: int, sources_by_id: dict) -> str:
    norm_map = {k: normalize_source(v) for k, v in sources_by_id.items()}
    return _env.get_template("chapter.md.j2").render(ch=ch, number=number, sources=norm_map)


def render_sop(
    scenario: dict,
    chapters: list,
    sources_list: list,
    verification_history: list | None = None,
    claim_traceability: list | None = None,
    citation_warnings: list | None = None,
) -> str:
    norm_sources = [normalize_source(s) for s in sources_list]
    by_id = {s["source_id"]: s for s in norm_sources}
    rendered = [render_chapter(c, i, by_id) for i, c in enumerate(chapters, 1)]
    title = scenario.get("sop_title") or f"Mental Wellness Crisis Response SOP: {scenario['name']}"
    return _env.get_template("sop.md.j2").render(
        title=title,
        scenario=scenario,
        chapters=chapters,
        rendered_chapters=rendered,
        sources_list=norm_sources,
        verification_history=verification_history or [],
        claim_traceability=claim_traceability or [],
        citation_warnings=citation_warnings or [],
    )


def build_sop_json(
    scenario: dict,
    chapters: list,
    sources_list: list,
    validation_status: str = "PENDING",
    version: str = "1.0-DRAFT",
    verification_history: list | None = None,
    claim_traceability: list | None = None,
    citation_warnings: list | None = None,
) -> dict:
    title = scenario.get("sop_title") or f"Mental Wellness Crisis Response SOP: {scenario['name']}"
    norm_sources = [normalize_source(s) for s in sources_list]
    by_id = {s["source_id"]: s for s in norm_sources}
    enriched_chapters = []
    for ch in chapters:
        ch_copy = copy.deepcopy(ch)
        refs = ch_copy.get("references") or []
        ch_copy["citation_statuses"] = {
            sid: (by_id[sid]["status"].upper() if sid in by_id else "UNKNOWN")
            for sid in refs
        }
        ch_copy["has_unverified_citations"] = any(
            sid not in by_id or by_id[sid]["status"] != "verified" for sid in refs
        )
        enriched_chapters.append(ch_copy)

    return {
        "title": title,
        "version": version,
        "validation_status": validation_status,
        "safety_notice": (
            "DRAFT OPERATIONAL GUIDANCE. REQUIRES QUALIFIED HUMAN REVIEW. "
            "Synthetic scenario only. Not an emergency response service. "
            "AI-generated SOP content is not legal advice or clinical approval."
        ),
        "scenario": {
            "scenario_id": scenario.get("scenario_id", ""),
            "name": scenario.get("name", ""),
            "organisation_type": scenario.get("organisation_type", ""),
            "target_audience": scenario.get("target_audience", ""),
            "jurisdiction": scenario.get("jurisdiction", "UNSPECIFIED"),
            "sop_scope": scenario.get("sop_scope", scenario.get("description", "")),
            "roles": scenario.get("roles", []),
            "synthetic": True,
        },
        "chapters": enriched_chapters,
        "sources_list": norm_sources,
        "verification_history": verification_history or [],
        "claim_traceability": claim_traceability or [],
        "citation_warnings": citation_warnings or [],
    }


def export_sop_bundle(
    sop_dir: Path,
    scenario: dict,
    chapters: list,
    sources_list: list,
    validation_status: str = "PENDING",
    version: str = "1.0-DRAFT",
    verification_history: list | None = None,
    claim_traceability: list | None = None,
    citation_warnings: list | None = None,
) -> dict[str, Path]:
    """Write final_sop.md, final_sop.json, and final_sop.pdf into sop_dir."""
    sop_dir = Path(sop_dir)
    sop_dir.mkdir(parents=True, exist_ok=True)
    md_text = render_sop(
        scenario,
        chapters,
        sources_list,
        verification_history=verification_history,
        claim_traceability=claim_traceability,
        citation_warnings=citation_warnings,
    )
    payload = build_sop_json(
        scenario,
        chapters,
        sources_list,
        validation_status=validation_status,
        version=version,
        verification_history=verification_history,
        claim_traceability=claim_traceability,
        citation_warnings=citation_warnings,
    )

    md_path = sop_dir / "final_sop.md"
    json_path = sop_dir / "final_sop.json"
    pdf_path = sop_dir / "final_sop.pdf"

    md_path.write_text(md_text, encoding="utf-8")
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    export_sop_pdf(payload, pdf_path)
    return {"markdown": md_path, "json": json_path, "pdf": pdf_path}
