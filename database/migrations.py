"""Versioned SQLite schema migrations."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _ensure_column(conn: sqlite3.Connection, table: str, col: str, ddl: str) -> None:
    if col not in _columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def _m001_extend_runs_and_tasks(conn: sqlite3.Connection) -> None:
    _ensure_column(conn, "runs", "sop_title", "TEXT DEFAULT ''")
    _ensure_column(conn, "runs", "mock_mode", "INTEGER DEFAULT 1")
    _ensure_column(conn, "runs", "require_human_review", "INTEGER DEFAULT 0")
    _ensure_column(conn, "runs", "human_review_status", "TEXT DEFAULT 'PENDING'")
    _ensure_column(conn, "runs", "reviewer", "TEXT DEFAULT ''")
    _ensure_column(conn, "runs", "reviewer_comments", "TEXT DEFAULT ''")
    _ensure_column(conn, "runs", "reviewed_at", "TEXT")
    _ensure_column(conn, "tasks", "start_time", "TEXT")
    _ensure_column(conn, "tasks", "completion_time", "TEXT")
    _ensure_column(conn, "tasks", "validation_result", "TEXT DEFAULT ''")


def _m002_indexes(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_project ON runs(project_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_logs_exec ON execution_logs(execution_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sources_exec ON research_sources(execution_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_docs_exec ON documents(execution_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_val_exec ON validation_reports(execution_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_reviews_exec ON human_reviews(execution_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_release_exec ON release_reports(execution_id)")


def _m003_strict_citation_policy(conn: sqlite3.Connection) -> None:
    for col, ddl in (
        ("publication_year", "TEXT"),
        ("document_version", "TEXT"),
        ("jurisdiction", "TEXT"),
        ("suggested_provision", "TEXT"),
        ("url_is_landing_page", "INTEGER DEFAULT 0"),
        ("related_claims_json", "TEXT DEFAULT '[]'"),
        ("reviewer_name", "TEXT"),
        ("verified_at", "TEXT"),
        ("review_notes", "TEXT"),
        ("discovered_by", "TEXT DEFAULT 'registry'"),
        ("legal_review_confirmed", "INTEGER DEFAULT 0"),
        ("legal_currency_notes", "TEXT"),
        ("url_check_status", "TEXT"),
        ("url_checked_at", "TEXT"),
        ("notes", "TEXT DEFAULT ''"),
    ):
        _ensure_column(conn, "research_sources", col, ddl)

    for col, ddl in (
        ("citation_warnings_json", "TEXT DEFAULT '[]'"),
        ("claim_traceability_json", "TEXT DEFAULT '[]'"),
        ("unverified_sources_json", "TEXT DEFAULT '[]'"),
    ):
        _ensure_column(conn, "validation_reports", col, ddl)

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS source_verification_history (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          execution_id TEXT NOT NULL,
          source_id TEXT NOT NULL,
          previous_status TEXT,
          new_status TEXT NOT NULL,
          changed_by TEXT NOT NULL,
          actor_type TEXT NOT NULL,
          reason TEXT DEFAULT '',
          provision TEXT DEFAULT '',
          url TEXT DEFAULT '',
          changed_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_src_hist_exec ON source_verification_history(execution_id, source_id)"
    )


def _m004_sop_input_history(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sop_input_history (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          project_id TEXT NOT NULL,
          execution_id TEXT DEFAULT '',
          action TEXT NOT NULL DEFAULT 'created',
          project_name TEXT NOT NULL,
          sop_title TEXT NOT NULL,
          organization_type TEXT NOT NULL,
          target_audience TEXT DEFAULT '',
          jurisdiction TEXT DEFAULT 'UNSPECIFIED',
          sop_scope TEXT DEFAULT '',
          required_chapters_json TEXT DEFAULT '[]',
          additional_requirements TEXT DEFAULT '',
          roles_json TEXT DEFAULT '[]',
          provider TEXT DEFAULT 'mock',
          model TEXT DEFAULT 'mock-deterministic-v1',
          output_format TEXT DEFAULT 'all',
          mock_mode INTEGER NOT NULL DEFAULT 1,
          entered_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sop_input_hist_entered ON sop_input_history(entered_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sop_input_hist_proj ON sop_input_history(project_id)"
    )
    existing = conn.execute("SELECT COUNT(*) FROM sop_input_history").fetchone()[0]
    if existing == 0:
        conn.execute(
            """
            INSERT INTO sop_input_history (
              project_id, execution_id, action, project_name, sop_title,
              organization_type, target_audience, jurisdiction, sop_scope,
              required_chapters_json, additional_requirements, roles_json,
              provider, model, output_format, mock_mode, entered_at
            )
            SELECT
              project_id, '', 'created', project_name, sop_title,
              organization_type, target_audience, jurisdiction, sop_scope,
              required_chapters_json, additional_requirements, roles_json,
              provider, model, output_format, mock_mode, created_at
            FROM projects
            ORDER BY created_at ASC
            """
        )


def _m005_audit_report(conn: sqlite3.Connection) -> None:
    _ensure_column(conn, "validation_reports", "audit_report_json", "TEXT DEFAULT '{}'")


def _m006_rag_vectors(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS rag_vectors (
          id TEXT PRIMARY KEY,
          collection TEXT NOT NULL,
          execution_id TEXT DEFAULT '',
          source_id TEXT DEFAULT '',
          vector_json TEXT NOT NULL,
          payload_json TEXT NOT NULL,
          updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_rag_vectors_coll_exec ON rag_vectors(collection, execution_id)"
    )


def _m007_sop_versions(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sop_versions (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          execution_id TEXT NOT NULL,
          project_id TEXT NOT NULL,
          version_number INTEGER NOT NULL,
          label TEXT DEFAULT '',
          avg_rubric_score REAL DEFAULT 0.0,
          validation_score REAL DEFAULT 0.0,
          audit_verdict TEXT DEFAULT '',
          chapters_json TEXT NOT NULL,
          rubric_results_json TEXT DEFAULT '[]',
          audit_report_json TEXT DEFAULT '{}',
          created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sop_versions_exec ON sop_versions(execution_id, version_number DESC)"
    )


MIGRATIONS = [
    (1, "extend_runs_and_tasks", _m001_extend_runs_and_tasks),
    (2, "add_indexes", _m002_indexes),
    (3, "strict_citation_policy", _m003_strict_citation_policy),
    (4, "sop_input_history", _m004_sop_input_history),
    (5, "audit_report_column", _m005_audit_report),
    (6, "rag_vectors", _m006_rag_vectors),
    (7, "sop_versions", _m007_sop_versions),
]


def apply_migrations(conn: sqlite3.Connection) -> list[int]:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
          version INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          applied_at TEXT NOT NULL
        )
        """
    )
    applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()}
    newly_applied: list[int] = []
    for version, name, fn in MIGRATIONS:
        if version not in applied:
            fn(conn)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?,?,?)",
                (version, name, _now()),
            )
            newly_applied.append(version)
    conn.commit()
    return newly_applied
