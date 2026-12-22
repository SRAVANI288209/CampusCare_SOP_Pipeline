import json
from pathlib import Path

from schemas.errors import ScenarioError
from validators.privacy import find_sensitive

REQUIRED = {"scenario_id": str, "name": str, "organisation_type": str, "jurisdiction": str, "roles": list}


def validate_scenario(s: dict) -> dict:
    if not isinstance(s, dict):
        raise ScenarioError("scenario must be a JSON object")
    for k, t in REQUIRED.items():
        if not isinstance(s.get(k), t):
            raise ScenarioError(f"scenario field '{k}' missing or not {t.__name__}")
    if s.get("synthetic") is not True:
        raise ScenarioError("scenario must declare \"synthetic\": true (real personal data is never allowed)")
    if not s["roles"] or not all(isinstance(r, str) and r.strip() for r in s["roles"]):
        raise ScenarioError("scenario roles must be a non-empty list of strings")
    kinds = find_sensitive(json.dumps(s))
    if kinds:
        raise ScenarioError(f"scenario appears to contain personal data ({', '.join(kinds)})")
    return s


def load_scenario(path) -> dict:
    return validate_scenario(json.loads(Path(path).read_text(encoding="utf-8")))
