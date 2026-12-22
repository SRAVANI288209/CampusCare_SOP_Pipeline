"""Configuration loading and .env environment support. Defaults live in config/default.json."""
import copy
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = ROOT / "config" / "default.json"
DEFAULT_ENV_PATH = ROOT / ".env"


def load_env(path=None, override: bool = False) -> dict[str, str]:
    """Load key=value pairs from a .env file into os.environ without leaking values."""
    env_path = Path(path) if path else DEFAULT_ENV_PATH
    loaded: dict[str, str] = {}
    if not env_path.is_file():
        return loaded
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
            val = val[1:-1]
        if override or not os.environ.get(key):
            if val:
                os.environ[key] = val
                loaded[key] = "***"  # Never return raw secrets
    return loaded


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path=None, overrides=None) -> dict:
    load_env()
    cfg = json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    if path:
        cfg = _merge(cfg, json.loads(Path(path).read_text(encoding="utf-8")))
    if overrides:
        cfg = _merge(cfg, overrides)
    return cfg


def resolve_path(p) -> Path:
    p = Path(p)
    return p if p.is_absolute() else ROOT / p


# Load .env on package import so all entrypoints (app.py, cli, uvicorn, tests) pick it up
load_env()
