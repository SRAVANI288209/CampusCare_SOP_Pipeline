"""Citation, claim traceability, and strict verification-status validation checks."""
from __future__ import annotations

import re

from research.registry import has_confirmed_provision, is_homepage_or_landing_url, normalize_source

_LEGAL_ASSERTION_RX = re.compile(
    r"\b(?:legally required|required by law|mandatory under (?:the )?(?:act|law|statute)|"
    r"statutory (?:duty|obligation|mandate) under|violates? (?:the )?(?:act|statute)|"
    r"under section \d+ of)\b",
    re.I,
)
_LEGAL_NEGATION_RX = re.compile(
    r"\b(?:not|never|does not|do not|to be confirmed|placeholder|no legal|neither|without)\b",
    re.I,
)


def check_citations(chapters: list, registry_ids: set):
    """Basic citation presence and registry-ID membership check."""
    errors, trace = [], {}
    for ch in chapters:
        refs = ch.get("references", [])
        if not refs:
            errors.append(f"[{ch.get('id')}] has no source references")
        for r in refs:
            if r not in registry_ids:
                errors.append(f"[{ch.get('id')}] cites unknown source '{r}' (not in research registry)")
            else:
                trace.setdefault(r, []).append(ch.get("id"))
    return errors, trace


def validate_citations_and_claims(chapters: list, sources: list[dict]) -> dict:
    """Validate citation traceability, verification status labels, legal claims, and unsupported claims."""
    by_id = {s["source_id"]: normalize_source(s) for s in sources if s.get("source_id")}
    errors: list[str] = []
    warnings: list[str] = []
    trace: dict[str, list[str]] = {}
    claim_trace: list[dict] = []

    for ch in chapters:
        cid = ch.get("id", "?")
        refs = list(ch.get("references") or [])
        if not refs:
            msg = f"[{cid}] has no source references (missing citations)"
            errors.append(msg)
            warnings.append(msg)

        for r in refs:
            if r not in by_id:
                msg = f"[{cid}] cites unknown source '{r}' (not in research registry)"
                errors.append(msg)
                warnings.append(msg)
                continue
            trace.setdefault(r, []).append(cid)
            src = by_id[r]
            st = src["status"]
            if st == "rejected":
                msg = f"[{cid}] cites REJECTED source '{r}' ({src.get('review_notes') or 'rejected by human reviewer'})"
                errors.append(msg)
                warnings.append(msg)
            elif st != "verified":
                warnings.append(
                    f"[{cid}] cites UNVERIFIED source '{r}' (status=unverified): claims require human review before reliance"
                )
            if is_homepage_or_landing_url(src.get("url"), bool(src.get("url_is_landing_page"))):
                warnings.append(
                    f"[{cid}] source '{r}' uses a homepage/landing URL rather than a direct deep document URL"
                )
            if not has_confirmed_provision(src.get("provision")):
                warnings.append(
                    f"[{cid}] source '{r}' lacks a confirmed exact provision, section, chapter, or page"
                )

        # Check chapter text for assertive legal obligation statements without a verified legal source
        has_verified_legal = any(
            r in by_id and by_id[r]["source_type"] == "legal" and by_id[r]["status"] == "verified"
            for r in refs
        )
        text_blobs = [str(ch.get("purpose") or "")]
        text_blobs += [str(s.get("step") or "") for s in ch.get("steps", [])]
        text_blobs += [str(row.get("action") or "") for row in ch.get("decision_table", [])]
        for blob in text_blobs:
            if _LEGAL_ASSERTION_RX.search(blob) and not _LEGAL_NEGATION_RX.search(blob) and not has_verified_legal:
                warnings.append(
                    f"[{cid}] assertive legal obligation language detected without a human-verified legal source"
                )

        # Claim-level traceability
        raw_claims = ch.get("claims") or []
        if raw_claims:
            for idx, cl in enumerate(raw_claims, 1):
                cl_id = cl.get("claim_id") or f"{cid}-C{idx}"
                cl_text = str(cl.get("claim_text") or cl.get("text") or "").strip()
                cl_type = str(cl.get("claim_type") or "guidance").strip().lower()
                cl_sids = list(cl.get("source_ids") or [])
                cl_warnings: list[str] = []
                supported = cl.get("supported", True) is not False and cl.get("support_status") != "unsupported"

                if not cl_sids:
                    supported = False
                    w = f"[{cid}] unsupported claim ({cl_id}) '{cl_text[:80]}' has no supporting source citation"
                    cl_warnings.append(w)
                    warnings.append(w)
                else:
                    for sid in cl_sids:
                        if sid not in by_id:
                            supported = False
                            w = f"[{cid}] claim ({cl_id}) cites unknown source '{sid}'"
                            cl_warnings.append(w)
                            warnings.append(w)
                        elif by_id[sid]["status"] == "rejected":
                            supported = False
                            w = f"[{cid}] claim ({cl_id}) relies on REJECTED source '{sid}'"
                            cl_warnings.append(w)
                            warnings.append(w)
                        if sid not in refs:
                            w = f"[{cid}] claim ({cl_id}) cites '{sid}' which is not listed in chapter references"
                            cl_warnings.append(w)
                            warnings.append(w)

                    if cl_type == "legal":
                        legal_sids = [sid for sid in cl_sids if sid in by_id and by_id[sid]["source_type"] == "legal"]
                        if not legal_sids:
                            supported = False
                            w = (
                                f"[{cid}] legal claim ({cl_id}) cites only non-legal guidance/research sources; "
                                "general guidance must not be presented as a legal obligation"
                            )
                            cl_warnings.append(w)
                            warnings.append(w)
                        elif not any(by_id[sid]["status"] == "verified" for sid in legal_sids):
                            w = (
                                f"[{cid}] legal claim ({cl_id}) relies on UNVERIFIED legal source(s) "
                                f"{legal_sids}; requires human legal review"
                            )
                            cl_warnings.append(w)
                            warnings.append(w)

                if cl.get("supported") is False or cl.get("support_status") == "unsupported":
                    supported = False
                    w = f"[{cid}] claim ({cl_id}) '{cl_text[:80]}' does not match or is unsupported by cited source"
                    if w not in cl_warnings:
                        cl_warnings.append(w)
                        warnings.append(w)

                statuses = {
                    sid: (by_id[sid]["status"].upper() if sid in by_id else "UNKNOWN")
                    for sid in cl_sids
                }
                requires_hr = (
                    (not cl_sids)
                    or (not supported)
                    or any(st != "VERIFIED" for st in statuses.values())
                )
                claim_trace.append(
                    {
                        "chapter_id": cid,
                        "claim_id": cl_id,
                        "claim_text": cl_text,
                        "claim_type": cl_type,
                        "source_ids": cl_sids,
                        "citation_statuses": statuses,
                        "supported": supported,
                        "requires_human_review": requires_hr,
                        "warnings": cl_warnings,
                    }
                )
        else:
            # Synthesize a chapter-level claim trace record from purpose when explicit claims list is omitted
            statuses = {
                r: (by_id[r]["status"].upper() if r in by_id else "UNKNOWN")
                for r in refs
            }
            supported = bool(refs) and all(r in by_id and by_id[r]["status"] != "rejected" for r in refs)
            requires_hr = (not refs) or (not supported) or any(st != "VERIFIED" for st in statuses.values())
            claim_trace.append(
                {
                    "chapter_id": cid,
                    "claim_id": f"{cid}-SUMMARY",
                    "claim_text": str(ch.get("purpose") or ch.get("title") or cid),
                    "claim_type": "guidance",
                    "source_ids": refs,
                    "citation_statuses": statuses,
                    "supported": supported,
                    "requires_human_review": requires_hr,
                    "warnings": [],
                }
            )

    # Deduplicate warnings while preserving order
    dedup_warnings = list(dict.fromkeys(warnings))
    return {
        "errors": errors,
        "warnings": dedup_warnings,
        "trace": trace,
        "claim_trace": claim_trace,
        "unverified_claims": [c for c in claim_trace if c["requires_human_review"]],
        "unsupported_claims": [c for c in claim_trace if not c["supported"]],
    }
