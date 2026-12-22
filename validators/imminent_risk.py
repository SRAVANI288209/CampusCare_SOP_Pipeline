"""Immediate-danger step: built from research/emergency.json and checked in chapters."""
import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[1] / "research" / "emergency.json"
REQUIRED = ["acting_role", "backup_role", "after_hours_cover",
            "emergency_number", "crisis_line", "verified_by"]


def load() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}


def build_step(cfg: dict) -> dict:
    v = {k: str(cfg.get(k) or f"[CONFIRM {k}]") for k in REQUIRED}
    text = (f"If a person may be in immediate danger: {v['acting_role']} calls {v['emergency_number']} immediately, "
            f"without waiting for approval. A trained person stays with them or on the line, if safe. "
            f"Mental health support line: {v['crisis_line']}. Then inform {v['backup_role']}. "
            f"Outside working hours: {v['after_hours_cover']}. "
            f"After the person is safe, record time, actions and handover.")
    return {"step": text, "owner": v["acting_role"], "human_approval_required": False}


def add_step(chapters: list, cfg: dict | None = None) -> list:
    cfg = load() if cfg is None else cfg
    for ch in chapters:
        if ch.get("id") == "escalation":
            step = build_step(cfg)
            if step not in ch.get("steps", []):
                ch["steps"] = [step] + list(ch.get("steps", []))
    return chapters


def check(chapters: list, cfg: dict | None = None) -> dict:
    cfg = load() if cfg is None else cfg
    missing = [k for k in REQUIRED if not cfg.get(k)]
    found = any(build_step(cfg) in ch.get("steps", []) for ch in chapters if ch.get("id") == "escalation")
    reasons = [f"research/emergency.json is missing: {', '.join(missing)}"] if missing else []
    if not found:
        reasons.append("Escalation chapter has no immediate-danger step")
    return {"id": "imminent_risk_action", "status": "FAIL" if reasons else "PASS",
            "critical": True, "reason": "; ".join(reasons)}
