import json
import tempfile
from pathlib import Path

from config import ROOT, load_config
from orchestrator import AgentManager, StateManager
from providers import MockProvider


def scenario(name="s1_university.json"):
    return json.loads((ROOT / "data" / "scenarios" / name).read_text(encoding="utf-8"))


def make_manager(tmp, provider=None, state=None, retries=3):
    cfg = load_config(overrides={"qa": {"run_tests": False}, "retry": {"max_attempts": retries, "backoff_seconds": 0.0}})
    state = state or StateManager(Path(tmp) / "t.db")
    mgr = AgentManager(provider or MockProvider(), state, cfg, output_root=Path(tmp) / "out", ai_log_dir=Path(tmp) / "log")
    return mgr, state


def tmpdir():
    return tempfile.TemporaryDirectory()
