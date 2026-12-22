"""Strict, dependency-free structured-output validation and LLM JSON parsing."""
from __future__ import annotations

import json
import re

from .errors import MalformedOutputError

_SCALARS = {
    "str": lambda v: isinstance(v, str),
    "int": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "bool": lambda v: isinstance(v, bool),
    "dict": lambda v: isinstance(v, dict),
    "list": lambda v: isinstance(v, list),
    "list[str]": lambda v: isinstance(v, list) and all(isinstance(i, str) for i in v),
    "list[dict]": lambda v: isinstance(v, list) and all(isinstance(i, dict) for i in v),
}


def validate_against(data, schema: dict) -> list:
    """Schema: {field: type}. Prefix type with '?' for optional. Returns error strings."""
    if not isinstance(data, dict):
        return ["root: expected a JSON object"]
    errors = []
    for key, spec in schema.items():
        optional = spec.startswith("?")
        tname = spec.lstrip("?")
        if tname not in _SCALARS:
            errors.append(f"schema error: unknown type '{tname}' for '{key}'")
            continue
        if key not in data:
            if not optional:
                errors.append(f"missing required field '{key}'")
            continue
        if data[key] is None and optional:
            continue
        if not _SCALARS[tname](data[key]):
            errors.append(f"field '{key}' must be {tname}")
    return errors


def parse_llm_json(text: str) -> dict:
    """Parse an LLM reply that should be a single JSON object (tolerates code fences)."""
    if not isinstance(text, str) or not text.strip():
        raise MalformedOutputError("empty LLM response")
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    try:
        obj = json.loads(s)
    except json.JSONDecodeError as e:
        raise MalformedOutputError(f"LLM response is not valid JSON: {e}") from e
    if not isinstance(obj, dict):
        raise MalformedOutputError("LLM response JSON must be an object")
    return obj
