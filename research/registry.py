"""Research source registry: strict citation policy, validation, and human verification rules."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from urllib.parse import urlparse

from schemas.errors import CitationPolicyError

REQUIRED_FIELDS = [
    "source_id",
    "title",
    "organization",
    "publication_date",
    "provision",
    "url",
    "source_type",
    "status",
]

VALID_STATUSES = {"unverified", "verified", "rejected"}
VALID_SOURCE_TYPES = {"legal", "guidance", "research", "other"}
AI_ACTOR_TYPES = {
    "ai",
    "ai_agent",
    "agent",
    "llm",
    "model",
    "system",
    "pipeline",
    "auto",
    "retry",
    "background_task",
    "url_check",
}
HUMAN_ACTOR_TYPES = {"human", "human_reviewer", "counsel", "legal_reviewer"}
AI_NAME_TOKENS = {"ai", "agent", "llm", "bot", "gpt", "gemini", "claude", "system", "pipeline", "auto", "url_check"}
PLACEHOLDER_TOKENS = ("TO_BE_CONFIRMED", "PLACEHOLDER", "UNVERIFIED", "TBD", "UNKNOWN")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def is_homepage_or_landing_url(url: str | None, url_is_landing_page: bool = False) -> bool:
    """Return True if the URL is empty, invalid, a site homepage, or explicitly flagged as a landing page."""
    if url_is_landing_page:
        return True
    raw = str(url or "").strip()
    if not raw:
        return True
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return True
    path = (parsed.path or "").strip("/")
    if not path and not parsed.query and not parsed.fragment:
        return True
    if path.lower() in {"index.html", "index.htm", "home", "en", "en/home"} and not parsed.query and not parsed.fragment:
        return True
    return False


def has_confirmed_provision(provision: str | None) -> bool:
    """Return True only when an exact provision, section, chapter, page, or paragraph is present (not a placeholder)."""
    raw = str(provision or "").strip()
    if not raw:
        return False
    upper = raw.upper()
    if upper in {"N/A", "NONE", "-", "NULL"}:
        return False
    return not any(tok in upper for tok in PLACEHOLDER_TOKENS)


def _extract_year(pub_date: str | None, explicit_year: str | None = None) -> str | None:
    if explicit_year is not None and str(explicit_year).strip():
        return str(explicit_year).strip()
    raw = str(pub_date or "").strip()
    m = re.match(r"^(\d{4})\b", raw)
    return m.group(1) if m else None


def normalize_source(source: dict) -> dict:
    """Return a normalized copy of a source dict with all required citation metadata fields."""
    s = copy.deepcopy(source)
    status = str(s.get("status") or s.get("verification_status") or "unverified").strip().lower()
    if status not in VALID_STATUSES:
        status = "unverified"
    stype = str(s.get("source_type") or s.get("evidence_type") or "other").strip().lower()
    if stype not in VALID_SOURCE_TYPES:
        stype = "other"

    url = s.get("url")
    landing = bool(s.get("url_is_landing_page", False)) or is_homepage_or_landing_url(url)
    pub_date = s.get("publication_date")
    related_claims = s.get("related_claims")
    if isinstance(related_claims, str):
        related_claims = [related_claims] if related_claims.strip() else []
    elif not isinstance(related_claims, list):
        related_claims = []

    out = {
        "source_id": str(s.get("source_id", "")).strip(),
        "organization": s.get("organization") or None,
        "title": s.get("title") or None,
        "publication_year": _extract_year(pub_date, s.get("publication_year")),
        "publication_date": pub_date if pub_date not in ("", None) else None,
        "document_version": s.get("document_version") or None,
        "jurisdiction": s.get("jurisdiction") or None,
        "source_type": stype,
        "provision": s.get("provision") if s.get("provision") not in ("", None) else None,
        "suggested_provision": s.get("suggested_provision") or None,
        "url": url if url not in ("", None) else None,
        "url_is_landing_page": landing,
        "related_claims": [str(c) for c in related_claims if str(c).strip()],
        "status": status,
        "reviewer_name": s.get("reviewer_name") or None,
        "verified_at": s.get("verified_at") or None,
        "review_notes": s.get("review_notes") or None,
        "discovered_by": s.get("discovered_by") or "registry",
        "legal_review_confirmed": bool(s.get("legal_review_confirmed", False)),
        "legal_currency_notes": s.get("legal_currency_notes") or None,
        "url_check_status": s.get("url_check_status") or None,
        "url_checked_at": s.get("url_checked_at") or None,
        "notes": s.get("notes") or "",
    }
    out["flags"] = flags_for(out)
    return out


def load_registry(path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    sources = data["sources"]
    normalized: list[dict] = []
    for raw in sources:
        missing = [f for f in REQUIRED_FIELDS if f not in raw]
        if missing:
            raise ValueError(f"registry entry {raw.get('source_id')} missing fields: {missing}")
        if raw.get("status") not in VALID_STATUSES:
            raise ValueError(f"registry entry {raw.get('source_id')} has invalid status: {raw.get('status')}")
        if raw.get("source_type") not in VALID_SOURCE_TYPES:
            raise ValueError(f"registry entry {raw.get('source_id')} has invalid source_type: {raw.get('source_type')}")
        norm = normalize_source(raw)
        # Guard against unreviewed or invalidly pre-verified entries in static JSON
        if norm["status"] == "verified":
            if (
                not norm.get("reviewer_name")
                or not norm.get("verified_at")
                or is_homepage_or_landing_url(norm.get("url"), bool(norm.get("url_is_landing_page")))
                or not has_confirmed_provision(norm.get("provision"))
            ):
                norm["status"] = "unverified"
                norm["flags"] = flags_for(norm)
        normalized.append(norm)
    ids = [s["source_id"] for s in normalized]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate source_id in registry")
    return normalized


def flags_for(source: dict) -> list[str]:
    flags: list[str] = []
    status = str(source.get("status") or source.get("verification_status") or "unverified").lower()
    if status == "rejected":
        flags.append("REJECTED: marked unsuitable or unsupported by human reviewer")
    elif status != "verified":
        flags.append("UNVERIFIED: requires human verification before reliance")

    if not has_confirmed_provision(source.get("provision")):
        flags.append("PROVISION_NOT_CONFIRMED: exact provision/page/paragraph missing")
    if source.get("suggested_provision") and not has_confirmed_provision(source.get("provision")):
        flags.append("SUGGESTED_PROVISION_ONLY: AI-suggested provision requires human confirmation")

    url = str(source.get("url") or "").strip()
    if not url:
        flags.append("MISSING_DIRECT_URL: direct document URL not recorded")
    elif is_homepage_or_landing_url(url, bool(source.get("url_is_landing_page"))):
        flags.append("URL_IS_LANDING_PAGE: deep link to the exact document not recorded")

    pub = str(source.get("publication_date") or "").strip()
    if not pub or pub.upper().startswith("UNVERIFIED"):
        flags.append("DATE_UNVERIFIED")

    if not str(source.get("document_version") or "").strip():
        flags.append("VERSION_NOT_RECORDED: document version or edition not specified")

    jur = str(source.get("jurisdiction") or "").strip()
    if not jur or jur.upper() == "UNSPECIFIED":
        flags.append("JURISDICTION_UNSPECIFIED")

    stype = str(source.get("source_type") or source.get("evidence_type") or "").lower()
    if stype == "legal" and status != "verified":
        flags.append("LEGAL_REVIEW_REQUIRED: applicability, currency, amendments, and exact provision require human legal review")
    return flags


def assert_human_actor(actor_type: str, actor_name: str | None = None) -> None:
    """Enforce that only an authorised human reviewer (never AI/automation) can confirm or reject a source."""
    at = str(actor_type or "").strip().lower()
    if at in AI_ACTOR_TYPES or at not in HUMAN_ACTOR_TYPES:
        raise CitationPolicyError(
            f"Automated actor '{actor_type}' is prohibited from verifying or approving sources. "
            "Explicit human review is required."
        )
    name = str(actor_name or "").strip()
    if len(name) < 2:
        raise CitationPolicyError("A human reviewer name or identifier (at least 2 characters) is required.")
    tokens = set(re.findall(r"[a-z_]+", name.lower()))
    if tokens and tokens.issubset(AI_NAME_TOKENS):
        raise CitationPolicyError(f"Reviewer identity '{name}' appears to be an AI/automated actor, not a human reviewer.")


def build_discovered_source(data: dict, actor_type: str = "ai_agent") -> dict:
    """Create a newly discovered source record. Always defaults to 'unverified'; rejects AI attempts to pre-verify."""
    at = str(actor_type or "ai_agent").strip().lower()
    requested_status = str(data.get("status") or data.get("verification_status") or "unverified").strip().lower()
    if at in AI_ACTOR_TYPES and requested_status == "verified":
        raise CitationPolicyError("AI agents cannot mark a source as 'verified'. Newly discovered sources must remain 'unverified'.")

    candidate = copy.deepcopy(data)
    # Never allow AI discovery to set verified/rejected or fabricate reviewer metadata
    candidate["status"] = "unverified"
    candidate["reviewer_name"] = None
    candidate["verified_at"] = None
    candidate["review_notes"] = None
    candidate["legal_review_confirmed"] = False
    candidate["discovered_by"] = at

    if at in AI_ACTOR_TYPES:
        # Any AI-proposed provision is stored strictly as a suggestion requiring human confirmation
        raw_prov = candidate.get("provision")
        if raw_prov and has_confirmed_provision(raw_prov) and not candidate.get("suggested_provision"):
            candidate["suggested_provision"] = f"[AI suggestion — requires human confirmation] {raw_prov}"
        candidate["provision"] = "TO_BE_CONFIRMED_BY_HUMAN_REVIEWER"

    if not candidate.get("publication_date"):
        candidate["publication_date"] = "UNVERIFIED_DATE"
    if not candidate.get("url"):
        candidate["url"] = ""
    return normalize_source(candidate)


def suggest_provision(source: dict, suggested_text: str, actor_type: str = "ai_agent") -> dict:
    """Attach an AI-suggested provision labelled for human confirmation without changing verification status."""
    out = normalize_source(source)
    label = str(suggested_text or "").strip()
    if not label:
        raise CitationPolicyError("suggested_provision cannot be empty.")
    if not label.lower().startswith("[ai suggestion"):
        label = f"[AI suggestion — requires human confirmation] {label}"
    out["suggested_provision"] = label
    # Strictly retain existing non-verified status (never upgrade to verified)
    if out["status"] == "verified" and str(actor_type).lower() in AI_ACTOR_TYPES:
        raise CitationPolicyError("AI agents cannot verify sources.")
    if out["status"] not in ("verified", "rejected"):
        out["status"] = "unverified"
    out["flags"] = flags_for(out)
    return out


def record_url_check(source: dict, accessible: bool, http_status: int | None = None, detail: str = "") -> dict:
    """Record the outcome of an automated URL accessibility check.

    CRITICAL POLICY: A successful URL check NEVER changes verification status.
    """
    out = normalize_source(source)
    status_label = "ACCESSIBLE" if accessible else "INACCESSIBLE"
    if http_status is not None:
        status_label = f"{status_label} (HTTP {http_status})"
    if detail:
        status_label = f"{status_label}: {detail[:120]}"
    out["url_check_status"] = status_label
    out["url_checked_at"] = _now()
    # Explicitly preserve verification status; never upgrade unverified -> verified
    out["flags"] = flags_for(out)
    return out


def verify_or_reject_source(
    source: dict,
    new_status: str,
    reviewer_name: str,
    review_notes: str = "",
    actor_type: str = "human",
    *,
    explicit_confirmation: bool = False,
    url: str | None = None,
    provision: str | None = None,
    url_is_landing_page: bool | None = None,
    publication_year: str | None = None,
    publication_date: str | None = None,
    document_version: str | None = None,
    jurisdiction: str | None = None,
    legal_review_confirmed: bool | None = None,
    legal_currency_notes: str | None = None,
    related_claims: list[str] | None = None,
) -> dict:
    """Apply a human verification decision after enforcing all strict citation-policy checks."""
    assert_human_actor(actor_type, reviewer_name)

    target = str(new_status or "").strip().lower()
    if target not in VALID_STATUSES:
        raise CitationPolicyError(f"Invalid verification status '{new_status}'. Allowed: {sorted(VALID_STATUSES)}")

    out = normalize_source(source)
    if url is not None:
        out["url"] = url.strip() or None
        # Re-evaluate landing-page status when reviewer supplies a new URL unless explicitly overridden
        if url_is_landing_page is None:
            out["url_is_landing_page"] = is_homepage_or_landing_url(out["url"])
    if url_is_landing_page is not None:
        out["url_is_landing_page"] = bool(url_is_landing_page) or is_homepage_or_landing_url(out.get("url"))
    if provision is not None:
        out["provision"] = provision.strip() or None
    if publication_date is not None:
        out["publication_date"] = publication_date.strip() or None
        out["publication_year"] = _extract_year(out["publication_date"], publication_year)
    elif publication_year is not None:
        out["publication_year"] = publication_year.strip() or None
    if document_version is not None:
        out["document_version"] = document_version.strip() or None
    if jurisdiction is not None:
        out["jurisdiction"] = jurisdiction.strip() or None
    if legal_review_confirmed is not None:
        out["legal_review_confirmed"] = bool(legal_review_confirmed)
    if legal_currency_notes is not None:
        out["legal_currency_notes"] = legal_currency_notes.strip() or None
    if related_claims is not None:
        out["related_claims"] = [str(c).strip() for c in related_claims if str(c).strip()]

    if target == "verified":
        if not explicit_confirmation:
            raise CitationPolicyError(
                "Explicit human confirmation is required before a source can be marked 'verified'."
            )
        if not out.get("url") or is_homepage_or_landing_url(out.get("url"), bool(out.get("url_is_landing_page"))):
            raise CitationPolicyError(
                "Cannot mark source 'verified': a direct deep document URL is required (homepage or landing URLs are not permitted)."
            )
        if not has_confirmed_provision(out.get("provision")):
            raise CitationPolicyError(
                "Cannot mark source 'verified': an exact confirmed provision, section, chapter, page, or paragraph is required."
            )
        if out["source_type"] == "legal":
            if not out.get("legal_review_confirmed"):
                raise CitationPolicyError(
                    "Cannot mark legal source 'verified': human legal review confirmation (applicability, currency, amendments) is required."
                )
            if not out.get("jurisdiction") or str(out.get("jurisdiction")).upper() == "UNSPECIFIED":
                raise CitationPolicyError(
                    "Cannot mark legal source 'verified': jurisdiction must be explicitly specified."
                )

    if target == "rejected" and not str(review_notes or "").strip():
        raise CitationPolicyError("Review notes explaining the reason are required when rejecting a source.")

    out["status"] = target
    out["reviewer_name"] = reviewer_name.strip()
    out["verified_at"] = _now()
    out["review_notes"] = str(review_notes or "").strip()
    out["flags"] = flags_for(out)
    return out
