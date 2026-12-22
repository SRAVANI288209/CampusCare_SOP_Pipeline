"""Initialise the SQLite database, run versioned migrations, and seed synthetic scenarios/projects."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from config import ROOT, resolve_path, load_config
from database.migrations import apply_migrations

SCHEMA = ROOT / "database" / "schema.sql"
SCENARIO_DIR = ROOT / "data" / "scenarios"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db(db_path=None) -> Path:
    cfg = load_config()
    path = resolve_path(db_path or cfg["paths"]["db"])
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    apply_migrations(conn)
    now = _now()
    default_chapters = json.dumps(
        ["purpose_scope", "roles", "recognition", "triage", "escalation", "handoff", "privacy", "review"]
    )
    for f in sorted(SCENARIO_DIR.glob("*.json")):
        s = json.loads(f.read_text(encoding="utf-8"))
        conn.execute(
            "INSERT OR REPLACE INTO scenarios VALUES (?,?,?)",
            (s["scenario_id"], s["name"], json.dumps(s)),
        )
        # Seed matching synthetic demo projects if not present
        conn.execute(
            """
            INSERT OR IGNORE INTO projects (
              project_id, project_name, sop_title, organization_type, target_audience,
              jurisdiction, sop_scope, required_chapters_json, additional_requirements,
              roles_json, provider, model, output_format, mock_mode, scenario_json,
              created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                s["scenario_id"],
                s["name"],
                f"Mental Wellness Crisis Response SOP: {s['name']}",
                s.get("organisation_type", "Wellness service"),
                "Staff, wellbeing leads, and designated responders",
                s.get("jurisdiction", "UNSPECIFIED"),
                s.get("description", "Synthetic crisis response scenario."),
                default_chapters,
                "",
                json.dumps(s.get("roles", ["Frontline staff", "Wellbeing lead"])),
                "mock",
                "mock-deterministic-v1",
                "all",
                1,
                json.dumps(s),
                now,
                now,
            ),
        )
    conn.commit()
    conn.close()
    return path


if __name__ == "__main__":
    print(f"initialised {init_db()}")
