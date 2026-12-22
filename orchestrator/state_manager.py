"""SQLite-backed shared project state: projects, runs, tasks, logs, research, documents, validation, reviews, releases."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from config import ROOT
from database.migrations import apply_migrations
from research.registry import (
    flags_for,
    normalize_source,
    record_url_check,
    verify_or_reject_source,
)
from schemas.errors import InvalidTransition, PipelineError
from schemas.models import ALLOWED_TRANSITIONS, TaskState


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class StateManager:
    def __init__(self, db_path):
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript((ROOT / "database" / "schema.sql").read_text(encoding="utf-8"))
        apply_migrations(self._conn)

    def close(self):
        with self._lock:
            self._conn.close()

    def _exec(self, sql, params=()):
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def _all(self, sql, params=()):
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def ping(self) -> bool:
        with self._lock:
            self._conn.execute("SELECT 1").fetchone()
            return True

    # ---- projects ------------------------------------------------------------------------
    def create_project(self, data: dict) -> dict:
        now = _now()
        pid = data.get("project_id") or f"proj-{uuid.uuid4().hex[:8]}"
        scenario = data.get("scenario") or {
            "scenario_id": pid,
            "name": data["project_name"],
            "sop_title": data["sop_title"],
            "synthetic": True,
            "organisation_type": data["organization_type"],
            "target_audience": data.get("target_audience", ""),
            "jurisdiction": data.get("jurisdiction", "UNSPECIFIED"),
            "sop_scope": data.get("sop_scope", ""),
            "required_chapters": data.get("required_chapters", []),
            "additional_requirements": data.get("additional_requirements", ""),
            "roles": data.get("roles", ["Frontline staff", "Wellbeing lead"]),
            "description": data.get("sop_scope", ""),
        }
        self._exec(
            """
            INSERT INTO projects (
              project_id, project_name, sop_title, organization_type, target_audience,
              jurisdiction, sop_scope, required_chapters_json, additional_requirements,
              roles_json, provider, model, output_format, mock_mode, scenario_json,
              created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                pid,
                data["project_name"],
                data["sop_title"],
                data["organization_type"],
                data.get("target_audience", ""),
                data.get("jurisdiction", "UNSPECIFIED"),
                data.get("sop_scope", ""),
                json.dumps(data.get("required_chapters", [])),
                data.get("additional_requirements", ""),
                json.dumps(data.get("roles", [])),
                data.get("provider", "mock"),
                data.get("model", "mock-deterministic-v1"),
                data.get("output_format", "all"),
                1 if data.get("mock_mode", True) else 0,
                json.dumps(scenario),
                now,
                now,
            ),
        )
        proj = self.get_project(pid)
        if proj:
            self.record_sop_input(proj, action="created")
        return proj

    def record_sop_input(
        self,
        project_row: dict,
        execution_id: str = "",
        action: str = "created",
        provider: str | None = None,
        model: str | None = None,
        output_format: str | None = None,
        mock_mode: bool | None = None,
    ) -> dict:
        now = _now()
        req_chapters = project_row.get("required_chapters_json")
        if req_chapters is None:
            req_chapters = json.dumps(project_row.get("required_chapters", []))
        roles = project_row.get("roles_json")
        if roles is None:
            roles = json.dumps(project_row.get("roles", []))
        cur = self._exec(
            """
            INSERT INTO sop_input_history (
              project_id, execution_id, action, project_name, sop_title,
              organization_type, target_audience, jurisdiction, sop_scope,
              required_chapters_json, additional_requirements, roles_json,
              provider, model, output_format, mock_mode, entered_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                project_row["project_id"],
                execution_id or "",
                action,
                project_row["project_name"],
                project_row["sop_title"],
                project_row["organization_type"],
                project_row.get("target_audience", ""),
                project_row.get("jurisdiction", "UNSPECIFIED"),
                project_row.get("sop_scope", ""),
                req_chapters,
                project_row.get("additional_requirements") or "",
                roles,
                provider or project_row.get("provider", "mock"),
                model or project_row.get("model", "mock-deterministic-v1"),
                output_format or project_row.get("output_format", "all"),
                1 if (project_row.get("mock_mode", 1) if mock_mode is None else mock_mode) else 0,
                now,
            ),
        )
        rows = self._all("SELECT * FROM sop_input_history WHERE id=?", (cur.lastrowid,))
        return rows[0]

    def link_or_record_sop_input(
        self,
        project_row: dict,
        execution_id: str,
        provider: str,
        model: str,
        output_format: str,
        mock_mode: bool,
    ) -> dict:
        latest = self._all(
            "SELECT * FROM sop_input_history WHERE project_id=? ORDER BY id DESC LIMIT 1",
            (project_row["project_id"],),
        )
        if latest and latest[0].get("action") == "created" and not latest[0].get("execution_id"):
            self._exec(
                "UPDATE sop_input_history SET execution_id=?, provider=?, model=?, output_format=?, mock_mode=? WHERE id=?",
                (execution_id, provider, model, output_format, 1 if mock_mode else 0, latest[0]["id"]),
            )
            return self._all("SELECT * FROM sop_input_history WHERE id=?", (latest[0]["id"],))[0]
        return self.record_sop_input(
            project_row,
            execution_id=execution_id,
            action="run",
            provider=provider,
            model=model,
            output_format=output_format,
            mock_mode=mock_mode,
        )

    def list_sop_input_history(self, project_id: str | None = None, limit: int = 100) -> list[dict]:
        lim = max(1, min(int(limit), 500))
        if project_id:
            return self._all(
                "SELECT * FROM sop_input_history WHERE project_id=? ORDER BY id DESC LIMIT ?",
                (project_id, lim),
            )
        return self._all("SELECT * FROM sop_input_history ORDER BY id DESC LIMIT ?", (lim,))

    def get_project(self, project_id: str) -> dict | None:
        rows = self._all("SELECT * FROM projects WHERE project_id=?", (project_id,))
        return rows[0] if rows else None

    def list_projects(self) -> list[dict]:
        return self._all("SELECT * FROM projects ORDER BY created_at DESC")

    # ---- runs ----------------------------------------------------------------------------
    def create_run(
        self,
        run_id,
        project_id,
        scenario,
        provider,
        model,
        config,
        sop_title: str = "",
        mock_mode: bool = True,
        require_human_review: bool = False,
    ):
        self._exec(
            """
            INSERT OR IGNORE INTO runs (
              run_id, project_id, scenario_id, scenario_json, provider, model,
              status, started_at, finished_at, config_json, sop_title, mock_mode,
              require_human_review, human_review_status
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                run_id,
                project_id,
                scenario.get("scenario_id", project_id),
                json.dumps(scenario),
                provider,
                model,
                "RUNNING",
                _now(),
                None,
                json.dumps(config),
                sop_title or scenario.get("sop_title") or f"Mental Wellness Crisis Response SOP: {scenario.get('name', '')}",
                1 if mock_mode else 0,
                1 if require_human_review else 0,
                "PENDING",
            ),
        )

    def get_run(self, run_id):
        rows = self._all("SELECT * FROM runs WHERE run_id=?", (run_id,))
        return rows[0] if rows else None

    def list_runs(self):
        return self._all(
            "SELECT run_id, project_id, scenario_id, sop_title, provider, model, mock_mode, "
            "status, human_review_status, require_human_review, started_at, finished_at "
            "FROM runs ORDER BY started_at"
        )

    def set_run_status(self, run_id, status, finished=False):
        self._exec(
            "UPDATE runs SET status=?, finished_at=? WHERE run_id=?",
            (status, _now() if finished else None, run_id),
        )

    def update_run_provider(self, run_id, provider, model):
        self._exec(
            "UPDATE runs SET provider=?, model=?, status='RUNNING', finished_at=NULL WHERE run_id=?",
            (provider, model, run_id),
        )

    def set_human_review(self, run_id: str, status: str, reviewer: str, comments: str) -> str:
        ts = _now()
        with self._lock:
            self._exec(
                "UPDATE runs SET human_review_status=?, reviewer=?, reviewer_comments=?, reviewed_at=? WHERE run_id=?",
                (status, reviewer, comments, ts, run_id),
            )
            self._exec(
                "INSERT INTO human_reviews (execution_id, status, reviewer, comments, created_at) VALUES (?,?,?,?,?)",
                (run_id, status, reviewer, comments, ts),
            )
        return ts

    def list_human_reviews(self, run_id: str) -> list[dict]:
        return self._all("SELECT * FROM human_reviews WHERE execution_id=? ORDER BY id DESC", (run_id,))

    # ---- tasks ---------------------------------------------------------------------------
    def register_task(self, run_id, spec, depends_on):
        self._exec(
            "INSERT OR IGNORE INTO tasks (run_id, task_id, agent_id, state, depends_on, spec_json) VALUES (?,?,?,?,?,?)",
            (run_id, spec.task_id, spec.agent_id, TaskState.PENDING.value, json.dumps(depends_on), json.dumps(spec.to_dict())),
        )

    def get_task(self, run_id, task_id):
        rows = self._all("SELECT * FROM tasks WHERE run_id=? AND task_id=?", (run_id, task_id))
        return rows[0] if rows else None

    def list_tasks(self, run_id):
        return self._all("SELECT * FROM tasks WHERE run_id=? ORDER BY rowid", (run_id,))

    def get_state(self, run_id, task_id) -> TaskState:
        return TaskState(self.get_task(run_id, task_id)["state"])

    def transition(self, run_id, task_id, new: TaskState, detail=None):
        with self._lock:
            cur = self.get_state(run_id, task_id)
            if new not in ALLOWED_TRANSITIONS[cur]:
                raise InvalidTransition(f"{task_id}: {cur.value} -> {new.value} is not allowed")
            now = _now()
            if new == TaskState.IN_PROGRESS:
                self._exec(
                    "UPDATE tasks SET state=?, start_time=COALESCE(start_time, ?) WHERE run_id=? AND task_id=?",
                    (new.value, now, run_id, task_id),
                )
            elif new in (TaskState.APPROVED, TaskState.FAILED):
                self._exec(
                    "UPDATE tasks SET state=?, completion_time=? WHERE run_id=? AND task_id=?",
                    (new.value, now, run_id, task_id),
                )
            else:
                self._exec("UPDATE tasks SET state=? WHERE run_id=? AND task_id=?", (new.value, run_id, task_id))
            self.add_event(run_id, task_id, "STATE", {"from": cur.value, "to": new.value, **(detail or {})})

    def force_reset(self, run_id, task_id, reason):
        """Recovery only (resume): return a non-APPROVED task to PENDING."""
        with self._lock:
            cur = self.get_state(run_id, task_id)
            if cur == TaskState.APPROVED:
                raise InvalidTransition("cannot reset an APPROVED task")
            self._exec(
                "UPDATE tasks SET state='PENDING', attempts=0, completion_time=NULL WHERE run_id=? AND task_id=?",
                (run_id, task_id),
            )
            self.add_event(run_id, task_id, "RESET", {"from": cur.value, "reason": reason})

    def increment_attempts(self, run_id, task_id) -> int:
        with self._lock:
            self._exec("UPDATE tasks SET attempts=attempts+1 WHERE run_id=? AND task_id=?", (run_id, task_id))
            return self.get_task(run_id, task_id)["attempts"]

    def save_result(self, run_id, task_id, result, usage):
        val_summary = "PASS" if result.status == "success" else "FAIL"
        if result.validation_results:
            if result.validation_results.get("skipped"):
                val_summary = "SKIPPED"
            elif result.validation_results.get("schema_errors"):
                val_summary = "SCHEMA_FAIL"
        self._exec(
            "UPDATE tasks SET output_json=?, evidence_json=?, validation_json=?, errors_json=?, metadata_json=?, "
            "prompt_tokens=prompt_tokens+?, completion_tokens=completion_tokens+?, cost=cost+?, duration_s=duration_s+?, "
            "validation_result=? WHERE run_id=? AND task_id=?",
            (
                json.dumps(result.structured_output),
                json.dumps(result.evidence),
                json.dumps(result.validation_results),
                json.dumps(result.errors),
                json.dumps(result.execution_metadata),
                usage["prompt_tokens"],
                usage["completion_tokens"],
                usage["cost"],
                result.execution_metadata.get("duration_s", 0),
                val_summary,
                run_id,
                task_id,
            ),
        )

    def get_approved_output(self, run_id, task_id) -> dict:
        t = self.get_task(run_id, task_id)
        if t is None or t["state"] != TaskState.APPROVED.value:
            raise PipelineError(f"output of '{task_id}' is not APPROVED; downstream agents may not consume it")
        return json.loads(t["output_json"])

    # ---- events / logs / transcripts / escalations ---------------------------------------
    def add_event(self, run_id, task_id, event_type, detail=None):
        self._exec(
            "INSERT INTO events (run_id, task_id, ts, event_type, detail_json) VALUES (?,?,?,?,?)",
            (run_id, task_id, _now(), event_type, json.dumps(detail or {})),
        )

    def list_events(self, run_id):
        return self._all("SELECT * FROM events WHERE run_id=? ORDER BY id", (run_id,))

    def add_execution_log(self, execution_id: str, level: str, message: str, task_id: str = "-", agent_id: str = "-", details: dict | None = None):
        self._exec(
            "INSERT INTO execution_logs (execution_id, task_id, agent_id, ts, level, message, details_json) VALUES (?,?,?,?,?,?,?)",
            (execution_id, task_id, agent_id, _now(), level, message, json.dumps(details or {})),
        )

    def list_execution_logs(self, execution_id: str) -> list[dict]:
        return self._all("SELECT * FROM execution_logs WHERE execution_id=? ORDER BY id", (execution_id,))

    def add_transcript(self, run_id, task_id, agent_id, req, resp_text, provider, model, pt, ct, cost, error=None):
        self._exec(
            "INSERT INTO transcripts (run_id, task_id, agent_id, ts, tag, provider, model, system_prompt, prompt, "
            "response, prompt_tokens, completion_tokens, cost, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, task_id, agent_id, _now(), req.tag, provider, model, req.system, req.prompt, resp_text, pt, ct, cost, error),
        )

    def list_transcripts(self, run_id):
        return self._all("SELECT * FROM transcripts WHERE run_id=? ORDER BY id", (run_id,))

    def escalate(self, run_id, task_id, reason):
        self._exec(
            "INSERT INTO escalations (run_id, task_id, ts, reason) VALUES (?,?,?,?)",
            (run_id, task_id, _now(), reason),
        )

    def list_escalations(self, run_id):
        return self._all("SELECT * FROM escalations WHERE run_id=? ORDER BY id", (run_id,))

    # ---- research / validation / documents / releases / settings -------------------------
    @staticmethod
    def _row_to_registry_dict(row: dict) -> dict:
        return normalize_source(
            {
                "source_id": row["source_id"],
                "title": row["title"],
                "organization": row["organization"],
                "publication_date": row.get("publication_date"),
                "publication_year": row.get("publication_year"),
                "document_version": row.get("document_version"),
                "jurisdiction": row.get("jurisdiction"),
                "url": row.get("url"),
                "url_is_landing_page": bool(row.get("url_is_landing_page", 0)),
                "provision": row.get("provision"),
                "suggested_provision": row.get("suggested_provision"),
                "related_claims": json.loads(row.get("related_claims_json") or "[]"),
                "status": row.get("verification_status", "unverified"),
                "source_type": row.get("evidence_type", "guidance"),
                "reviewer_name": row.get("reviewer_name"),
                "verified_at": row.get("verified_at"),
                "review_notes": row.get("review_notes"),
                "discovered_by": row.get("discovered_by") or "registry",
                "legal_review_confirmed": bool(row.get("legal_review_confirmed", 0)),
                "legal_currency_notes": row.get("legal_currency_notes"),
                "url_check_status": row.get("url_check_status"),
                "url_checked_at": row.get("url_checked_at"),
                "notes": row.get("notes") or "",
            }
        )

    def save_research_sources(self, execution_id: str, sources: list[dict], flags: list[dict]) -> None:
        flags_by_id: dict[str, list[str]] = {}
        for f in flags:
            flags_by_id.setdefault(f["source_id"], []).append(f["flag"])
        now = _now()
        with self._lock:
            existing_rows = {r["source_id"]: r for r in self.list_research_sources(execution_id)}
            seen_history = {
                r["source_id"]
                for r in self._all(
                    "SELECT DISTINCT source_id FROM source_verification_history WHERE execution_id=?",
                    (execution_id,),
                )
            }
            for s in sources:
                norm = normalize_source(s)
                sid = norm["source_id"]
                ex = existing_rows.get(sid)
                # Preserve existing human verification decisions across retries/resumes
                if ex is not None and (
                    ex.get("verification_status") in ("verified", "rejected") or bool(ex.get("reviewer_name"))
                ):
                    preserved = self._row_to_registry_dict(ex)
                    self._exec(
                        "UPDATE research_sources SET flags_json=? WHERE id=?",
                        (json.dumps(preserved["flags"]), ex["id"]),
                    )
                    continue

                # Never allow pipeline/agent saves to promote a source to 'verified'
                if norm["status"] == "verified":
                    norm["status"] = "unverified"
                    norm["reviewer_name"] = None
                    norm["verified_at"] = None
                merged_flags = list(dict.fromkeys(flags_by_id.get(sid, []) + flags_for(norm)))

                if ex is not None:
                    self._exec(
                        """
                        UPDATE research_sources SET
                          title=?, organization=?, publication_date=?, publication_year=?,
                          document_version=?, jurisdiction=?, url=?, url_is_landing_page=?,
                          provision=?, suggested_provision=?, related_claims_json=?,
                          verification_status=?, evidence_type=?, flags_json=?,
                          discovered_by=?, notes=?
                        WHERE id=?
                        """,
                        (
                            norm["title"] or "",
                            norm["organization"] or "",
                            norm["publication_date"] or "",
                            norm["publication_year"],
                            norm["document_version"],
                            norm["jurisdiction"],
                            norm["url"] or "",
                            1 if norm["url_is_landing_page"] else 0,
                            norm["provision"] or "",
                            norm["suggested_provision"],
                            json.dumps(norm["related_claims"]),
                            norm["status"],
                            norm["source_type"],
                            json.dumps(merged_flags),
                            norm["discovered_by"],
                            norm["notes"],
                            ex["id"],
                        ),
                    )
                else:
                    self._exec(
                        """
                        INSERT INTO research_sources (
                          execution_id, source_id, title, organization, publication_date,
                          publication_year, document_version, jurisdiction, url, url_is_landing_page,
                          provision, suggested_provision, related_claims_json, verification_status,
                          evidence_type, flags_json, reviewer_name, verified_at, review_notes,
                          discovered_by, legal_review_confirmed, legal_currency_notes,
                          url_check_status, url_checked_at, notes
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """,
                        (
                            execution_id,
                            sid,
                            norm["title"] or "",
                            norm["organization"] or "",
                            norm["publication_date"] or "",
                            norm["publication_year"],
                            norm["document_version"],
                            norm["jurisdiction"],
                            norm["url"] or "",
                            1 if norm["url_is_landing_page"] else 0,
                            norm["provision"] or "",
                            norm["suggested_provision"],
                            json.dumps(norm["related_claims"]),
                            norm["status"],
                            norm["source_type"],
                            json.dumps(merged_flags),
                            None,
                            None,
                            None,
                            norm["discovered_by"],
                            0,
                            norm["legal_currency_notes"],
                            norm["url_check_status"],
                            norm["url_checked_at"],
                            norm["notes"],
                        ),
                    )
                if sid not in seen_history:
                    self._exec(
                        """
                        INSERT INTO source_verification_history (
                          execution_id, source_id, previous_status, new_status, changed_by,
                          actor_type, reason, provision, url, changed_at
                        ) VALUES (?,?,?,?,?,?,?,?,?,?)
                        """,
                        (
                            execution_id,
                            sid,
                            None,
                            norm["status"],
                            norm["discovered_by"],
                            "pipeline",
                            "Initial source registration (unverified pending human review)",
                            norm["provision"] or "",
                            norm["url"] or "",
                            now,
                        ),
                    )
                    seen_history.add(sid)

    def update_source_verification(
        self,
        execution_id: str,
        source_id: str,
        new_status: str,
        reviewer_name: str,
        review_notes: str = "",
        actor_type: str = "human",
        **kwargs,
    ) -> dict:
        with self._lock:
            rows = self._all(
                "SELECT * FROM research_sources WHERE execution_id=? AND source_id=? ORDER BY id LIMIT 1",
                (execution_id, source_id),
            )
            if not rows:
                raise LookupError(f"Source '{source_id}' not found for execution '{execution_id}'")
            row = rows[0]
            prev_status = row["verification_status"]
            current = self._row_to_registry_dict(row)
            updated = verify_or_reject_source(
                current,
                new_status=new_status,
                reviewer_name=reviewer_name,
                review_notes=review_notes,
                actor_type=actor_type,
                **kwargs,
            )
            self._exec(
                """
                UPDATE research_sources SET
                  url=?, url_is_landing_page=?, provision=?, publication_date=?,
                  publication_year=?, document_version=?, jurisdiction=?,
                  related_claims_json=?, verification_status=?, flags_json=?,
                  reviewer_name=?, verified_at=?, review_notes=?,
                  legal_review_confirmed=?, legal_currency_notes=?
                WHERE id=?
                """,
                (
                    updated["url"] or "",
                    1 if updated["url_is_landing_page"] else 0,
                    updated["provision"] or "",
                    updated["publication_date"] or "",
                    updated["publication_year"],
                    updated["document_version"],
                    updated["jurisdiction"],
                    json.dumps(updated["related_claims"]),
                    updated["status"],
                    json.dumps(updated["flags"]),
                    updated["reviewer_name"],
                    updated["verified_at"],
                    updated["review_notes"],
                    1 if updated["legal_review_confirmed"] else 0,
                    updated["legal_currency_notes"],
                    row["id"],
                ),
            )
            self._exec(
                """
                INSERT INTO source_verification_history (
                  execution_id, source_id, previous_status, new_status, changed_by,
                  actor_type, reason, provision, url, changed_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    execution_id,
                    source_id,
                    prev_status,
                    updated["status"],
                    updated["reviewer_name"],
                    actor_type,
                    updated["review_notes"] or f"Status set to {updated['status']}",
                    updated["provision"] or "",
                    updated["url"] or "",
                    updated["verified_at"],
                ),
            )
            return updated

    def record_source_url_check(
        self,
        execution_id: str,
        source_id: str,
        accessible: bool,
        http_status: int | None = None,
        detail: str = "",
    ) -> dict:
        with self._lock:
            rows = self._all(
                "SELECT * FROM research_sources WHERE execution_id=? AND source_id=? ORDER BY id LIMIT 1",
                (execution_id, source_id),
            )
            if not rows:
                raise LookupError(f"Source '{source_id}' not found for execution '{execution_id}'")
            row = rows[0]
            current = self._row_to_registry_dict(row)
            checked = record_url_check(current, accessible=accessible, http_status=http_status, detail=detail)
            self._exec(
                "UPDATE research_sources SET url_check_status=?, url_checked_at=?, flags_json=? WHERE id=?",
                (checked["url_check_status"], checked["url_checked_at"], json.dumps(checked["flags"]), row["id"]),
            )
            self._exec(
                """
                INSERT INTO source_verification_history (
                  execution_id, source_id, previous_status, new_status, changed_by,
                  actor_type, reason, provision, url, changed_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    execution_id,
                    source_id,
                    checked["status"],
                    checked["status"],
                    "url_check",
                    "url_check",
                    f"URL check recorded ({checked['url_check_status']}); verification status unchanged",
                    checked["provision"] or "",
                    checked["url"] or "",
                    checked["url_checked_at"],
                ),
            )
            return checked

    def list_research_sources(self, execution_id: str) -> list[dict]:
        return self._all("SELECT * FROM research_sources WHERE execution_id=? ORDER BY id", (execution_id,))

    def list_research_sources_as_registry_dicts(self, execution_id: str) -> list[dict]:
        return [self._row_to_registry_dict(r) for r in self.list_research_sources(execution_id)]

    def list_source_verification_history(self, execution_id: str, source_id: str | None = None) -> list[dict]:
        if source_id:
            return self._all(
                "SELECT * FROM source_verification_history WHERE execution_id=? AND source_id=? ORDER BY id",
                (execution_id, source_id),
            )
        return self._all(
            "SELECT * FROM source_verification_history WHERE execution_id=? ORDER BY id",
            (execution_id,),
        )

    def save_validation_report(self, execution_id: str, report: dict) -> None:
        with self._lock:
            self._exec("DELETE FROM validation_reports WHERE execution_id=?", (execution_id,))
            self._exec(
                """
                INSERT INTO validation_reports (
                  execution_id, validation_score, passed, rubric_results_json,
                  missing_requirements_json, citation_problems_json, citation_warnings_json,
                  claim_traceability_json, unverified_sources_json, safety_flags_json,
                  contradictions_json, feedback_json, audit_report_json, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    execution_id,
                    float(report.get("validation_score", 0.0)),
                    1 if report.get("passed") else 0,
                    json.dumps(report.get("rubric_results", [])),
                    json.dumps(report.get("missing_requirements", [])),
                    json.dumps(report.get("citation_problems", [])),
                    json.dumps(report.get("citation_warnings", [])),
                    json.dumps(report.get("claim_traceability", [])),
                    json.dumps(report.get("unverified_sources", [])),
                    json.dumps(report.get("safety_flags", [])),
                    json.dumps(report.get("contradictions", [])),
                    json.dumps(report.get("feedback", [])),
                    json.dumps(report.get("audit_report", {})),
                    _now(),
                ),
            )

    def get_validation_report(self, execution_id: str) -> dict | None:
        rows = self._all("SELECT * FROM validation_reports WHERE execution_id=? ORDER BY id DESC LIMIT 1", (execution_id,))
        return rows[0] if rows else None

    def save_sop_version(
        self,
        execution_id: str,
        project_id: str,
        chapters: list[dict],
        rubric_results: list[dict] | None = None,
        audit_report: dict | None = None,
        avg_rubric_score: float = 0.0,
        validation_score: float = 0.0,
        label: str = "",
    ) -> dict:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(version_number), 0) FROM sop_versions WHERE execution_id=?",
                (execution_id,),
            ).fetchone()
            next_v = int(row[0] or 0) + 1
            verdict = str((audit_report or {}).get("final_verdict") or "")
            now = _now()
            self._exec(
                """
                INSERT INTO sop_versions (
                  execution_id, project_id, version_number, label,
                  avg_rubric_score, validation_score, audit_verdict,
                  chapters_json, rubric_results_json, audit_report_json, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    execution_id,
                    project_id,
                    next_v,
                    label or f"v{next_v}",
                    float(avg_rubric_score),
                    float(validation_score),
                    verdict,
                    json.dumps(chapters),
                    json.dumps(rubric_results or []),
                    json.dumps(audit_report or {}),
                    now,
                ),
            )
            return self.get_sop_version(execution_id, next_v)

    def list_sop_versions(self, execution_id: str) -> list[dict]:
        return self._all(
            "SELECT * FROM sop_versions WHERE execution_id=? ORDER BY version_number DESC",
            (execution_id,),
        )

    def get_sop_version(self, execution_id: str, version_number: int) -> dict | None:
        rows = self._all(
            "SELECT * FROM sop_versions WHERE execution_id=? AND version_number=?",
            (execution_id, int(version_number)),
        )
        return rows[0] if rows else None

    def save_document(self, doc: dict) -> dict:
        now = _now()
        doc_id = doc.get("document_id") or f"doc-{doc['execution_id']}"
        with self._lock:
            self._exec(
                """
                INSERT OR REPLACE INTO documents (
                  document_id, execution_id, project_id, title, version, format,
                  md_path, json_path, pdf_path, validation_status, summary_json, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    doc_id,
                    doc["execution_id"],
                    doc["project_id"],
                    doc["title"],
                    doc.get("version", "1.0-DRAFT"),
                    doc.get("format", "all"),
                    doc.get("md_path", ""),
                    doc.get("json_path", ""),
                    doc.get("pdf_path", ""),
                    doc.get("validation_status", "PENDING"),
                    json.dumps(doc.get("summary", {})),
                    now,
                ),
            )
        return self.get_document(doc_id)

    def get_document(self, document_id: str) -> dict | None:
        rows = self._all("SELECT * FROM documents WHERE document_id=?", (document_id,))
        if rows:
            return rows[0]
        rows = self._all("SELECT * FROM documents WHERE execution_id=? ORDER BY created_at DESC LIMIT 1", (document_id,))
        return rows[0] if rows else None

    def get_document_by_execution(self, execution_id: str) -> dict | None:
        rows = self._all("SELECT * FROM documents WHERE execution_id=? ORDER BY created_at DESC LIMIT 1", (execution_id,))
        return rows[0] if rows else None

    def list_documents(self, execution_id: str | None = None) -> list[dict]:
        if execution_id:
            return self._all("SELECT * FROM documents WHERE execution_id=? ORDER BY created_at DESC", (execution_id,))
        return self._all("SELECT * FROM documents ORDER BY created_at DESC")

    def save_release_report(self, execution_id: str, release_approved: bool, checks: list[dict], report_path: str, summary: str) -> None:
        with self._lock:
            self._exec("DELETE FROM release_reports WHERE execution_id=?", (execution_id,))
            self._exec(
                """
                INSERT INTO release_reports (execution_id, release_approved, checks_json, report_path, summary, created_at)
                VALUES (?,?,?,?,?,?)
                """,
                (execution_id, 1 if release_approved else 0, json.dumps(checks), report_path, summary, _now()),
            )

    def get_release_report(self, execution_id: str) -> dict | None:
        rows = self._all("SELECT * FROM release_reports WHERE execution_id=? ORDER BY id DESC LIMIT 1", (execution_id,))
        return rows[0] if rows else None

    def get_settings(self) -> dict:
        rows = self._all("SELECT key, value_json FROM app_settings")
        return {r["key"]: json.loads(r["value_json"]) for r in rows}

    def save_settings(self, updates: dict) -> dict:
        now = _now()
        with self._lock:
            for k, v in updates.items():
                if k.lower().endswith("api_key") or "secret" in k.lower():
                    continue  # Never persist secrets in SQLite
                self._exec(
                    "INSERT OR REPLACE INTO app_settings (key, value_json, updated_at) VALUES (?,?,?)",
                    (k, json.dumps(v), now),
                )
        return self.get_settings()
