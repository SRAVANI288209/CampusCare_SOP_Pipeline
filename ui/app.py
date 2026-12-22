"""Professional Gradio SaaS Dashboard wired strictly through ApiClient (FastAPI REST endpoints)."""
from __future__ import annotations

import html
import json

import gradio as gr

from ui.api_client import ApiClient
from ui.theme import CUSTOM_CSS, FONT_HEAD_HTML, build_theme

PAGES = [
    ("dashboard", "Dashboard"),
    ("create", "Create SOP Project"),
    ("monitor", "Agent Execution Monitor"),
    ("research", "Research & Evidence"),
    ("preview", "SOP Document Preview"),
    ("review", "Validation & Safety Review"),
    ("history", "Execution History"),
    ("settings", "Settings"),
]

CHAPTER_CHOICES = [
    ("Purpose, Scope & Limitations", "purpose_scope"),
    ("Roles & Responsibilities", "roles"),
    ("Recognising & Reporting Concerns", "recognition"),
    ("Initial Triage & Risk Decision Points", "triage"),
    ("Escalation Pathways", "escalation"),
    ("Documentation & Handoff", "handoff"),
    ("Privacy & Confidentiality", "privacy"),
    ("Human Review & Continuous Improvement", "review"),
]

STAGE_ORDER = [
    ("requirements", "Requirements"),
    ("research", "Research"),
    ("architect", "SOP Architect"),
    ("generation", "Generation"),
    ("safety", "Safety Review"),
    ("validation", "Validation"),
    ("qa", "QA Testing"),
    ("documentation", "Documentation"),
    ("release", "Release"),
]


def _badge(status: str, label: str | None = None) -> str:
    s = str(status or "IDLE")
    sl = s.lower()
    if s in ("COMPLETED", "APPROVED", "VALIDATED", "ok", "PASS", "passed") or sl == "verified":
        cls = "badge-ok"
    elif s in ("FAILED", "REJECTED", "BLOCKED", "degraded", "FAIL", "critical") or sl == "rejected":
        cls = "badge-err"
    elif s in ("AWAITING_HUMAN_REVIEW", "PENDING", "WARN", "major") or sl == "unverified":
        cls = "badge-warn"
    elif s in ("RUNNING", "IN_PROGRESS", "REVIEW", "ASSIGNED"):
        cls = "badge-purple"
    else:
        cls = "badge-muted"
    return f"<span class='badge {cls}'>{html.escape(label or s.replace('_', ' '))}</span>"


def _ts(v) -> str:
    return f"<span class='nowrap'>{html.escape(str(v)[:19].replace('T', ' '))}</span>"


def _nav_updates(active: int) -> list:
    return [gr.update(elem_classes=["nav-btn"] + (["nav-btn-active"] if i == active else [])) for i in range(len(PAGES))]


def _render_topbar(health: dict, active_eid: str | None) -> str:
    api_ok = bool(health.get("database_ok"))
    if health.get("mock_mode") or health.get("provider", "mock") == "mock":
        mode = "Offline mock mode"
    else:
        mode = "Gemini online, key " + ("ready" if health.get("api_key_configured") else "missing")
    eid = _badge("IDLE", active_eid) if active_eid else _badge("IDLE", "No execution selected")
    return f"""
    <div class="topbar">
      <div>
        <div class="topbar-title">Mental Wellness Crisis Response SOP Pipeline</div>
        <div class="topbar-sub">Synthetic scenarios only. Every draft needs qualified human review. Not legal advice or clinical approval.</div>
      </div>
      <div class="topbar-badges">
        {_badge("ok" if api_ok else "degraded", "Backend online" if api_ok else "Backend offline")}
        {_badge("RUNNING", mode)}
        {eid}
      </div>
    </div>
    """


def _render_dashboard_html(summary: dict) -> str:
    return f"""
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Total SOP Projects</div>
        <div class="kpi-value">{summary.get('total_projects', 0)}</div>
        <div class="kpi-sub">Synthetic operational templates</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Pipeline Executions</div>
        <div class="kpi-value">{summary.get('total_executions', 0)}</div>
        <div class="kpi-sub">Persisted in SQLite</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Successful Runs</div>
        <div class="kpi-value" style="color:var(--ok)">{summary.get('successful_executions', 0)}</div>
        <div class="kpi-sub">Approved &amp; released drafts</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Failed / Rejected</div>
        <div class="kpi-value" style="color:var(--err)">{summary.get('failed_executions', 0)}</div>
        <div class="kpi-sub">Blocked or awaiting fix</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Pending Human Review</div>
        <div class="kpi-value" style="color:var(--warn)">{summary.get('pending_human_reviews', 0)}</div>
        <div class="kpi-sub">Awaiting qualified sign-off</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Pipeline Status</div>
        <div style="margin-top:8px">{_badge(summary.get('overall_pipeline_status', 'IDLE'))}</div>
        <div class="kpi-sub">Real-time orchestrator state</div>
      </div>
    </div>
    """


def _render_table_html(headers: list[str], rows: list[list[str]], empty_msg: str = "No records available.") -> str:
    if not rows:
        return f"<div class='progress-wrap' style='color:var(--muted);text-align:center'>{html.escape(empty_msg)}</div>"
    ths = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    trs = []
    for row in rows:
        tds = "".join(f"<td>{cell}</td>" for cell in row)
        trs.append(f"<tr>{tds}</tr>")
    return f"<div class='saas-table-wrap'><table class='saas-table'><thead><tr>{ths}</tr></thead><tbody>{''.join(trs)}</tbody></table></div>"


LANES = [
    ("Draft", "Build the SOP", ["requirements", "research", "architect", "generation"]),
    ("Review", "Checks, then a person decides", ["safety", "validation", "gate"]),
    ("Release", "Only after approval", ["qa", "documentation", "release"]),
]


def _render_progress_and_dag_html(st: dict, agents: list[dict]) -> str:
    pct = int(st.get("progress_percent", 0))
    status = st.get("status", "UNKNOWN")
    hr = st.get("human_review_status", "PENDING")
    eid = html.escape(str(st.get("execution_id", "")))
    title = html.escape(str(st.get("sop_title", "") or eid))
    provider = html.escape(f"{st.get('provider', '')} / {st.get('model', '')}")
    labels = dict(STAGE_ORDER)
    by_task = {a["task_id"]: a for a in agents}

    def node(tid: str) -> str:
        if tid == "gate":
            cls = "gate-ok" if hr == "APPROVED" else "gate-err" if hr == "REJECTED" else ""
            return (f"<div class='dag-node gate {cls}'><div><div class='dag-name'>Human approval</div>"
                    f"<div class='dag-meta'>Required before release</div></div>{_badge(hr)}</div>")
        a = by_task.get(tid, {})
        state = a.get("state", "PENDING")
        cls = {"APPROVED": "dag-node-ok", "FAILED": "dag-node-err"}.get(state, "dag-node-run" if state in ("IN_PROGRESS", "REVIEW", "ASSIGNED") else "")
        return (f"<div class='dag-node {cls}'><div><div class='dag-name'>{html.escape(labels[tid])}</div>"
                f"<div class='dag-meta'>{a.get('duration_s', 0):.2f}s, {a.get('attempts', 0)} tries</div></div>{_badge(state)}</div>")

    lanes = "".join(
        f"<div class='lane'><div class='lane-title'>{t}</div><div class='lane-sub'>{sub}</div>{''.join(node(i) for i in ids)}</div>"
        for t, sub, ids in LANES
    )
    return f"""
    <div class="progress-wrap">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px">
        <div>
          <div style="font-family:var(--serif);font-size:20px;font-weight:600;color:var(--ink)">{title}</div>
          <div style="font-size:13px;color:var(--muted);margin-top:3px">
            Execution <code>{eid}</code> &middot; {provider} &middot; {st.get('duration_s', 0)}s elapsed
          </div>
        </div>
        <div style="display:flex;gap:8px;align-items:center">{_badge(status)} {_badge(hr, 'Review: ' + str(hr).replace('_', ' '))}</div>
      </div>
      <div class="progress-bar-bg"><div class="progress-bar-fill" style="width:{pct}%"></div></div>
      <div style="display:flex;justify-content:space-between;font-size:13px;color:var(--muted);margin-top:6px">
        <span>{st.get('approved_tasks', 0)} of {st.get('total_tasks', 9)} agents approved</span><span>{pct}%</span>
      </div>
      <div class="track">{lanes}</div>
    </div>
    """


def _render_logs_html(logs: list[dict]) -> str:
    if not logs:
        return "<div class='log-console' style='color:var(--faint)'>No execution logs recorded yet.</div>"
    lines = []
    for l in reversed(logs):
        lvl = html.escape(str(l.get("level", "INFO")).upper())
        ts = _ts(str(l.get("ts", "")))
        lines.append(
            f"<div class='log-line'><span class='log-ts'>{ts}</span><span class='log-lvl {lvl}'>{lvl}</span>"
            f"<span class='log-task'>[{html.escape(str(l.get('task_id', '-')))}]</span>"
            f"<span class='log-msg'>{html.escape(str(l.get('message', '')))}</span></div>"
        )
    return f"<div class='log-console'>{''.join(lines)}</div>"


def _render_validation_html(val: dict | None, status: str) -> str:
    if not val:
        return "<div class='progress-wrap' style='color:var(--muted)'>No validation report recorded yet for this execution.</div>"
    score = val.get("validation_score", 0.0)
    passed = val.get("passed", False)
    hr = val.get("human_review_status", "PENDING")
    reviewer = html.escape(str(val.get("reviewer") or "Not reviewed yet"))
    comments = html.escape(str(val.get("reviewer_comments") or "No reviewer comments yet"))
    return f"""
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Validation Score</div>
        <div class="kpi-value" style="color:var(--accent)">{score}%</div>
        <div class="kpi-sub">Rubric, citation &amp; safety checks</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Automated Validation</div>
        <div style="margin-top:8px">{_badge('VALIDATED' if passed else 'FAILED')}</div>
        <div class="kpi-sub">Deterministic gate</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Human Review Status</div>
        <div style="margin-top:8px">{_badge(hr)}</div>
        <div class="kpi-sub">Qualified reviewer decision</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Pipeline State</div>
        <div style="margin-top:8px">{_badge(status)}</div>
        <div class="kpi-sub">Release eligibility</div>
      </div>
    </div>
    <div class="progress-wrap" style="font-size:13px;color:var(--text)">
      <strong>Reviewer:</strong> {reviewer} &nbsp;&bull;&nbsp; <strong>Comments:</strong> {comments}
    </div>
    """


def build_ui(api: ApiClient) -> gr.Blocks:
    """Create the complete Gradio Blocks application wired strictly to ApiClient."""

    def _execution_choices() -> list[str]:
        try:
            return [r["run_id"] for r in api.list_executions()]
        except Exception:
            return []

    def _project_choices() -> list[tuple[str, str]]:
        try:
            return [(f"{p['project_name']} ({p['project_id']})", p["project_id"]) for p in api.list_projects()]
        except Exception:
            return []

    def _topbar(eid: str | None = None) -> str:
        try:
            return _render_topbar(api.health(), eid)
        except Exception:
            return _render_topbar({"database_ok": False, "mock_mode": True}, eid)

    def _load_dashboard(current: str | None = None):
        try:
            summary = api.dashboard_summary()
            rows = [
                [
                    f"<code>{html.escape(r['execution_id'])}</code>",
                    html.escape(r["project_id"]),
                    html.escape(r["sop_title"]),
                    _badge(r["provider"]),
                    _badge(r["status"]),
                    _badge(r["human_review_status"]),
                    _ts(r["started_at"]),
                ]
                for r in summary.get("latest_executions", [])
            ]
            table_html = _render_table_html(
                ["Execution ID", "Project", "SOP Title", "Provider", "Pipeline Status", "Human Review", "Started At"],
                rows,
                "No pipeline runs yet. Create a synthetic SOP project to start.",
            )
            choices = _execution_choices()
            pchoices = _project_choices()
            selected_eid = current if current in choices else (choices[0] if choices else None)
            return (
                _topbar(selected_eid),
                _render_dashboard_html(summary),
                table_html,
                gr.update(choices=choices, value=selected_eid),
                gr.update(choices=pchoices, value=pchoices[0][1] if pchoices else None),
            )
        except Exception as e:
            return _topbar(None), f"<div class='safety-banner'>Error loading dashboard: {html.escape(str(e))}</div>", "", gr.update(), gr.update()

    def _create_and_run(
        proj_name, sop_title, org_type, audience, jurisdiction, scope,
        req_chapters, extra_reqs, roles_text, provider, model, out_fmt, mock_mode, require_hr
    ):
        try:
            roles = [r.strip() for r in str(roles_text or "").split(",") if r.strip()]
            payload = {
                "project_name": proj_name,
                "sop_title": sop_title,
                "organization_type": org_type,
                "target_audience": audience,
                "jurisdiction": jurisdiction or "UNSPECIFIED",
                "sop_scope": scope,
                "required_chapters": req_chapters or [c[1] for c in CHAPTER_CHOICES],
                "additional_requirements": extra_reqs or "",
                "roles": roles or ["Frontline staff member", "Wellbeing lead", "Senior designated responder"],
                "provider": provider,
                "model": model or ("mock-deterministic-v1" if mock_mode else "gemini-2.5-flash"),
                "output_format": out_fmt,
                "mock_mode": bool(mock_mode),
                "synthetic": True,
            }
            proj = api.create_project(payload)
            started = api.run_pipeline(
                {
                    "project_id": proj["project_id"],
                    "provider": provider,
                    "model": payload["model"],
                    "mock_mode": bool(mock_mode),
                    "output_format": out_fmt,
                    "run_tests": False,
                    "require_human_approval": bool(require_hr),
                }
            )
            eid = started["execution_id"]
            choices = _execution_choices()
            if eid not in choices:
                choices.insert(0, eid)
            msg = f"Launched execution `{eid}` for `{proj['project_id']}` ({started['provider']} / {started['model']})."
            cls_updates = _nav_updates(2)
            return (
                _topbar(eid),
                msg,
                gr.update(choices=choices, value=eid),
                gr.update(visible=False),
                gr.update(visible=True),
                *cls_updates,
            )
        except Exception as e:
            cls_updates = _nav_updates(1)
            return _topbar(None), f"**Error:** {e}", gr.update(), gr.update(visible=True), gr.update(visible=False), *cls_updates

    def _run_existing_project(project_id, require_hr):
        try:
            if not project_id:
                cls_updates = _nav_updates(1)
                return _topbar(None), "Please select a project first.", gr.update(), gr.update(visible=True), gr.update(visible=False), *cls_updates
            started = api.run_pipeline({"project_id": project_id, "run_tests": False, "require_human_approval": bool(require_hr)})
            eid = started["execution_id"]
            choices = _execution_choices()
            if eid not in choices:
                choices.insert(0, eid)
            cls_updates = _nav_updates(2)
            return (
                _topbar(eid),
                f"Launched execution `{eid}` for `{project_id}`.",
                gr.update(choices=choices, value=eid),
                gr.update(visible=False),
                gr.update(visible=True),
                *cls_updates,
            )
        except Exception as e:
            cls_updates = _nav_updates(1)
            return _topbar(None), f"**Error:** {e}", gr.update(), gr.update(visible=True), gr.update(visible=False), *cls_updates

    def _load_monitor(eid: str | None):
        if not eid:
            return _topbar(None), "<div class='progress-wrap'>Select or launch an execution to monitor agents.</div>", "", "", "No active escalations."
        try:
            st = api.get_status(eid)
            agents = api.get_agents(eid)
            logs = api.get_logs(eid)
            agent_rows = [
                [
                    f"<strong>{html.escape(a['agent_name'])}</strong>",
                    _badge(a["state"]),
                    f"<code>{html.escape(a['task_id'])}</code>",
                    _ts((a.get("start_time") or "-")),
                    _ts((a.get("completion_time") or "-")),
                    f"{a.get('duration_s', 0.0):.3f}s",
                    str(a.get("retry_count", 0)),
                    _badge(a.get("validation_result") or "PENDING"),
                    html.escape(("; ".join(a.get("errors", []))[:180]) if a.get("errors") else "-"),
                ]
                for a in agents
            ]
            agents_html = _render_table_html(
                ["Agent Name", "Status", "Task ID", "Start Time", "Completion Time", "Duration", "Retries", "Validation", "Error Details"],
                agent_rows,
            )
            esc = st.get("escalations", [])
            esc_md = "\n".join(f"- **{e['task_id']}**: {e['reason']}" for e in esc) if esc else "No active escalations."
            return _topbar(eid), _render_progress_and_dag_html(st, agents), agents_html, _render_logs_html(logs), esc_md
        except Exception as e:
            return _topbar(eid), f"<div class='safety-banner'>Error: {html.escape(str(e))}</div>", "", "", ""

    def _source_form_values(s: dict | None):
        if not s:
            return "", "", "", "", "", False, False, False
        return (
            s.get("url") or "",
            s.get("provision") or "",
            s.get("document_version") or "",
            s.get("jurisdiction") or "",
            s.get("publication_date") or "",
            not bool(s.get("url_is_landing_page", True)),
            bool(s.get("legal_review_confirmed", False)),
            False,  # explicit_confirmation always starts unchecked
        )

    def _load_research(eid: str | None, selected_sid: str | None = None, res: dict | None = None):
        if not eid:
            return (
                "",
                "<div class='progress-wrap'>Select an execution to inspect research sources.</div>",
                gr.update(choices=[], value=None),
                "",
                "",
                "",
                "",
                "",
                False,
                False,
                False,
                "<div class='progress-wrap' style='color:var(--muted)'>No source verification history recorded yet.</div>",
            )
        try:
            res = res if res is not None else api.get_results(eid)
            srcs = res.get("research_sources", [])
            hist = res.get("source_verification_history", [])
            verified_n = sum(1 for s in srcs if s["verification_status"] == "verified")
            rejected_n = sum(1 for s in srcs if s["verification_status"] == "rejected")
            unverified_n = len(srcs) - verified_n - rejected_n
            flagged_n = sum(1 for s in srcs if s.get("flags"))
            kpis = f"""
            <div class="kpi-grid">
              <div class="kpi-card"><div class="kpi-label">Registered Sources</div><div class="kpi-value">{len(srcs)}</div></div>
              <div class="kpi-card"><div class="kpi-label">Human Verified</div><div class="kpi-value" style="color:var(--ok)">{verified_n}</div></div>
              <div class="kpi-card"><div class="kpi-label">Unverified</div><div class="kpi-value" style="color:var(--warn)">{unverified_n}</div></div>
              <div class="kpi-card"><div class="kpi-label">Rejected</div><div class="kpi-value" style="color:var(--err)">{rejected_n}</div></div>
              <div class="kpi-card"><div class="kpi-label">Flagged Items</div><div class="kpi-value" style="color:var(--accent)">{flagged_n}</div></div>
            </div>
            """
            rows = []
            for s in srcs:
                url_str = s.get("url") or ""
                url_cell = f"<a href='{html.escape(url_str)}' target='_blank'>{html.escape(url_str)}</a>" if url_str else "<em>Missing</em>"
                if s.get("url_is_landing_page"):
                    url_cell += "<br><span style='font-size:11px;color:var(--warn)'>Homepage/landing page only</span>"
                if s.get("url_check_status"):
                    url_cell += f"<br><span style='font-size:11px;color:var(--muted)'>URL check: {html.escape(s['url_check_status'])} (does not verify)</span>"

                prov_cell = f"<code>{html.escape(str(s.get('provision') or ''))}</code>"
                if s.get("suggested_provision"):
                    prov_cell += f"<br><span style='font-size:11px;color:var(--muted)'>{html.escape(s['suggested_provision'])}</span>"

                rev_cell = (
                    f"{html.escape(s['reviewer_name'])}<br>{_ts(s.get('verified_at') or '')}"
                    if s.get("reviewer_name")
                    else "<span style='color:var(--muted)'>Not reviewed</span>"
                )
                if s.get("review_notes"):
                    rev_cell += f"<br><span style='font-size:11px;color:var(--muted)'>{html.escape(s['review_notes'])}</span>"

                date_ver = html.escape(str(s.get("publication_date") or "N/A"))
                if s.get("document_version"):
                    date_ver += f"<br><span style='font-size:11px;color:var(--muted)'>{html.escape(s['document_version'])}</span>"

                rows.append(
                    [
                        f"<code>{html.escape(s['source_id'])}</code>",
                        f"<strong>{html.escape(s['title'])}</strong>",
                        html.escape(s["organization"]),
                        date_ver,
                        html.escape(str(s.get("jurisdiction") or "UNSPECIFIED")),
                        _badge(s["evidence_type"]),
                        url_cell,
                        prov_cell,
                        _badge(s["verification_status"], s["verification_status"].upper()),
                        html.escape("; ".join(s.get("flags", [])) or "None"),
                        rev_cell,
                    ]
                )

            table_html = _render_table_html(
                [
                    "Source ID", "Source Title", "Organization", "Date / Version", "Jurisdiction",
                    "Type", "URL", "Provision / Page", "Status", "Missing Info & Flags", "Human Reviewer",
                ],
                rows,
                "Research stage has not completed for this execution yet.",
            )

            hist_rows = [
                [
                    _ts(h.get("changed_at", "")),
                    f"<code>{html.escape(h.get('source_id', ''))}</code>",
                    _badge(h.get("previous_status") or "NONE"),
                    _badge(h.get("new_status", "unverified"), str(h.get("new_status", "unverified")).upper()),
                    html.escape(str(h.get("changed_by", ""))),
                    html.escape(str(h.get("actor_type", ""))),
                    html.escape(str(h.get("reason", ""))),
                ]
                for h in reversed(hist)
            ]
            hist_html = _render_table_html(
                ["Timestamp", "Source ID", "From", "To", "Changed By", "Actor", "Reason / Notes"],
                hist_rows,
                "No source verification audit events recorded yet.",
            )

            choices = [(f"{s['source_id']} [{s['verification_status'].upper()}] — {s['title'][:45]}", s["source_id"]) for s in srcs]
            valid_ids = {s["source_id"] for s in srcs}
            chosen = selected_sid if selected_sid in valid_ids else (srcs[0]["source_id"] if srcs else None)
            chosen_src = next((s for s in srcs if s["source_id"] == chosen), None)
            fvals = _source_form_values(chosen_src)
            return kpis, table_html, gr.update(choices=choices, value=chosen), *fvals, hist_html
        except Exception as e:
            return (
                "",
                f"<div class='safety-banner'>Error: {html.escape(str(e))}</div>",
                gr.update(),
                "",
                "",
                "",
                "",
                "",
                False,
                False,
                False,
                "",
            )

    def _on_select_source(eid: str | None, sid: str | None):
        if not eid or not sid:
            return "", "", "", "", "", False, False, False
        try:
            srcs = api.list_sources(eid)
            chosen = next((s for s in srcs if s["source_id"] == sid), None)
            return _source_form_values(chosen)
        except Exception:
            return "", "", "", "", "", False, False, False

    def _review_source(
        eid: str | None,
        sid: str | None,
        action: str,
        reviewer: str,
        notes: str,
        explicit_confirm: bool,
        direct_url: str,
        exact_provision: str,
        doc_version: str,
        jurisdiction: str,
        pub_date: str,
        is_direct_url: bool,
        legal_confirmed: bool,
    ):
        if not eid:
            return "**Error:** Select an execution first."
        if not sid:
            return "**Error:** Select a source first."
        if len((reviewer or "").strip()) < 2:
            return "**Enter your human reviewer name/identifier** before changing verification status."
        if action == "verified" and not explicit_confirm:
            return "**Explicit confirmation required:** Tick the human confirmation checkbox confirming you opened the source document and verified the exact provision."
        if action == "rejected" and not (notes or "").strip():
            return "**Enter review notes** explaining why this source is rejected."
        try:
            resp = api.verify_source(
                eid,
                sid,
                {
                    "status": action,
                    "reviewer_name": reviewer.strip(),
                    "review_notes": (notes or "").strip(),
                    "actor_type": "human",
                    "explicit_confirmation": bool(explicit_confirm),
                    "url": (direct_url or "").strip() or None,
                    "provision": (exact_provision or "").strip() or None,
                    "url_is_landing_page": not bool(is_direct_url),
                    "document_version": (doc_version or "").strip() or None,
                    "jurisdiction": (jurisdiction or "").strip() or None,
                    "publication_date": (pub_date or "").strip() or None,
                    "legal_review_confirmed": bool(legal_confirmed),
                },
            )
            return f"**Saved:** {resp['message']}"
        except Exception as e:
            return f"**Policy / Validation Error:** {e}"

    def _load_preview(eid: str | None, res: dict | None = None):
        if not eid:
            return "<div class='progress-wrap'>Select an execution to preview its generated SOP document.</div>", "", "", "", "{}"
        try:
            res = res if res is not None else api.get_results(eid)
            doc = res.get("document")
            if not doc:
                return (
                    f"<div class='progress-wrap'>No SOP document exported yet for <code>{html.escape(eid)}</code> "
                    f"(current status: {_badge(res.get('status', 'UNKNOWN'))}).</div>",
                    "",
                    "",
                    "",
                    "{}",
                )
            doc_id = html.escape(doc["document_id"])
            eid_esc = html.escape(str(doc.get("execution_id") or eid))
            dl_links = (
                f"<div style='display:flex;gap:8px;flex-wrap:wrap;margin-top:10px'>"
                f"<a class='badge badge-purple' style='text-decoration:none;padding:6px 12px' href='/api/documents/{doc_id}/download?format=pdf' download='{doc_id}.pdf'>&#11015; Direct Download PDF</a>"
                f"<a class='badge badge-muted' style='text-decoration:none;padding:6px 12px' href='/api/documents/{doc_id}/download?format=markdown' download='{doc_id}.md'>&#11015; Direct Download Markdown</a>"
                f"<a class='badge badge-muted' style='text-decoration:none;padding:6px 12px' href='/api/documents/{doc_id}/download?format=json' download='{doc_id}.json'>&#11015; Direct Download JSON</a>"
                f"<a class='badge badge-ok' style='text-decoration:none;padding:6px 12px' href='/api/executions/{eid_esc}/audit' download='{eid_esc}_audit.json'>&#11015; Direct Download audit.json</a>"
                f"</div>"
            )
            header_html = f"""
            <div class="progress-wrap">
              <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px">
                <div>
                  <div style="font-size:17px;font-weight:700;color:var(--ink)">{html.escape(doc['title'])}</div>
                  <div style="font-size:12px;color:var(--muted);margin-top:3px">
                    Document ID: <code>{doc_id}</code> &bull;
                    Version: <strong>{html.escape(doc['version'])}</strong> &bull;
                    Formats: {', '.join(doc.get('available_formats', []))}
                  </div>
                  {dl_links}
                </div>
                <div>{_badge(doc['validation_status'])}</div>
              </div>
            </div>
            """
            cit_rows = []
            for s in doc.get("source_citations", []):
                rev = (
                    f"{html.escape(s['reviewer_name'])} ({html.escape(str(s.get('verified_at') or '')[:10])})"
                    if s.get("reviewer_name")
                    else "Not reviewed"
                )
                cit_rows.append(
                    [
                        f"<code>{html.escape(s['source_id'])}</code>",
                        html.escape(str(s.get("title") or "")),
                        html.escape(str(s.get("organization") or "")),
                        html.escape(str(s.get("publication_date") or "N/A")),
                        html.escape(str(s.get("jurisdiction") or "UNSPECIFIED")),
                        _badge(s.get("source_type", "guidance")),
                        f"<code>{html.escape(str(s.get('provision') or ''))}</code>",
                        f"<a href='{html.escape(str(s.get('url') or ''))}' target='_blank'>{html.escape(str(s.get('url') or ''))}</a>",
                        _badge(s.get("status", "unverified"), str(s.get("status", "unverified")).upper()),
                        html.escape("; ".join(s.get("flags", [])) or "None"),
                        rev,
                    ]
                )
            cit_html = _render_table_html(
                [
                    "Source ID", "Title", "Organization", "Date", "Jurisdiction",
                    "Type", "Provision", "URL", "Status", "Flags", "Reviewer",
                ],
                cit_rows,
            )

            chk_rows = []
            for ch in doc.get("chapters", []):
                for item in ch.get("checklist", []):
                    chk_rows.append([f"<strong>{html.escape(ch.get('title', ch.get('id')))}</strong>", html.escape(item)])
            chk_html = _render_table_html(["Chapter", "Checklist Item"], chk_rows)

            return (
                header_html,
                doc.get("markdown_content", ""),
                cit_html,
                chk_html,
                json.dumps(doc.get("json_content", {}), indent=2),
            )
        except Exception as e:
            return f"<div class='safety-banner'>Error: {html.escape(str(e))}</div>", "", "", "", "{}"

    def _download_doc(eid: str | None, fmt: str):
        if not eid:
            return None, "Select an execution first."
        try:
            res = api.get_results(eid)
            doc = res.get("document")
            if not doc:
                return None, f"No SOP document exported yet for `{eid}`."
            out_path = api.download_document_to_temp(doc["document_id"], fmt)
            return out_path, f"Ready: [{doc['document_id']}.{fmt if fmt != 'markdown' else 'md'}](/api/documents/{doc['document_id']}/download?format={fmt})"
        except Exception as e:
            return None, f"**Download failed ({fmt}):** {e}"

    def _render_audit_html(audit: dict | None, eid: str | None = None) -> str:
        if not audit:
            return "<div class='progress-wrap' style='color:var(--muted)'>No second-LLM audit / vector DB RAG report recorded for this execution yet.</div>"
        thresh = float(audit.get("rubric_threshold", 95.0))
        avg_rub = audit.get("avg_chapter_rubric_score")
        meets = bool(audit.get("all_chapters_meet_threshold", True if avg_rub is None else avg_rub >= thresh))
        regen = int(audit.get("regen_attempts", 0))
        eid_esc = html.escape(str(eid or ""))
        audit_dl = (
            f"<div style='margin-bottom:10px'>"
            f"<a class='badge badge-ok' style='text-decoration:none;padding:6px 12px' href='/api/executions/{eid_esc}/audit' download='{eid_esc}_audit.json'>&#11015; Download audit.json</a>"
            f"</div>"
            if eid
            else ""
        )
        rubric_kpi = (
            f"<div class='kpi-card'>"
            f"<div class='kpi-label'>Rubric Target (&gt;= {int(thresh)}%)</div>"
            f"<div style='margin-top:6px'>{_badge('PASS' if meets else 'WARN', 'SATISFIED' if meets else 'BELOW TARGET')}</div>"
            f"<div class='kpi-sub'>Avg: {avg_rub if avg_rub is not None else '-'}% &middot; Regen attempts: {regen}</div>"
            f"</div>"
        )
        kpis = audit_dl + f"""
        <div class="kpi-grid">
          {rubric_kpi}
          <div class="kpi-card">
            <div class="kpi-label">Auditor LLM</div>
            <div style="font-weight:600;color:var(--ink);margin-top:4px">{html.escape(str(audit.get('auditor_provider', 'mock')))} / {html.escape(str(audit.get('auditor_model', 'mock-auditor-v1')))}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Audit Verdict</div>
            <div style="margin-top:6px">{_badge('APPROVED' if audit.get('approved') else 'WARN', str(audit.get('final_verdict', 'UNKNOWN')).replace('_', ' '))}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">RAG Recheck Rounds</div>
            <div class="kpi-value">{int(audit.get('recheck_rounds', 0))}</div>
            <div class="kpi-sub">Max {int(audit.get('max_recheck_rounds', 2))}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Vector Store (RAG)</div>
            <div style="font-weight:600;color:var(--ink);margin-top:4px"><code>{html.escape(str(audit.get('rag_backend', 'sqlite')))}</code></div>
            <div class="kpi-sub">{int(audit.get('vectors_indexed', 0))} indexed / {int(audit.get('total_vectors_in_collection', 0))} total in <code>{html.escape(str(audit.get('qdrant_collection', 'crisis_sop_evidence')))}</code></div>
          </div>
        </div>
        """
        rows = []
        for ca in audit.get("chapter_audits", []):
            srcs = ", ".join(
                f"{r.get('source_id')} ({r.get('score')})"
                for r in (ca.get("rag_sources") or [])
                if r.get("source_id")
            ) or "None"
            rows.append(
                [
                    f"<code>{html.escape(str(ca.get('chapter_id', '')))}</code>",
                    _badge("PASS" if ca.get("approved") else "WARN", str(ca.get("verdict", ""))),
                    f"{int(round(float(ca.get('confidence', 0.0)) * 100))}%",
                    html.escape(srcs),
                    html.escape("; ".join(ca.get("issues") or []) or "None"),
                ]
            )
        return kpis + _render_table_html(["Chapter", "Audit Verdict", "Confidence", "RAG Evidence Sources", "Issues"], rows, "No chapter audits recorded.")

    def _load_review(eid: str | None, res: dict | None = None):
        if not eid:
            return "<div class='progress-wrap'>Select an execution to inspect validation &amp; safety findings.</div>", "", "", ""
        try:
            res = res if res is not None else api.get_results(eid)
            val = res.get("validation_report")
            html_card = _render_validation_html(val, res.get("status", "UNKNOWN"))
            if not val:
                return html_card, "", "", ""
            rubric_rows = []
            for r in val.get("rubric_results", []):
                crit = r.get("criteria") or []
                if r.get("score") is not None:
                    score_cell = f"<strong>{r.get('score')}/{r.get('max_score', 100)}</strong>"
                    crit_passed = sum(1 for c in crit if c.get("passed"))
                    detail = (
                        f"{crit_passed}/{len(crit)} criteria passed"
                        if not r.get("errors")
                        else "; ".join(r.get("errors", []))
                    )
                else:
                    score_cell = "-"
                    detail = "; ".join(r.get("errors", [])) or "None"
                rubric_rows.append(
                    [
                        f"<code>{html.escape(r.get('chapter_id', ''))}</code>",
                        score_cell,
                        _badge("PASS" if r.get("passed") else "FAIL"),
                        html.escape(detail),
                    ]
                )
            rubric_html = _render_table_html(["Chapter ID", "Rubric Score", "Result", "Criteria / Errors"], rubric_rows)
            rubric_html += "<h3 style='margin-top:16px'>Second-LLM Audit, Vector DB RAG &amp; Recheck</h3>" + _render_audit_html(val.get("audit_report"), eid=eid)

            safety_rows = [
                [
                    f"<code>{html.escape(str(f.get('chapter_id', '')))}</code>",
                    _badge(f.get("severity", "major")),
                    f"<code>{html.escape(str(f.get('rule', '')))}</code>",
                    html.escape(str(f.get("detail", ""))),
                ]
                for f in val.get("safety_flags", [])
            ]
            safety_html = _render_table_html(["Chapter", "Severity", "Rule", "Detail"], safety_rows, "No safety flags detected.")

            missing = "\n".join(f"- {m}" for m in val.get("missing_requirements", [])) or "None"
            cit_probs = "\n".join(f"- {c}" for c in val.get("citation_problems", [])) or "None"
            cit_warns = "\n".join(f"- {w}" for w in val.get("citation_warnings", [])) or "None"
            unverified_claims = [c for c in val.get("claim_traceability", []) if c.get("requires_human_review")]
            claims_md = "\n".join(
                f"- `{c.get('claim_id')}` ({c.get('chapter_id')}): {c.get('claim_text', '')[:90]} "
                f"[sources: {', '.join(c.get('source_ids') or []) or 'NONE'}]"
                for c in unverified_claims[:12]
            ) or "None"
            contradictions = "\n".join(f"- {c}" for c in val.get("contradictions", [])) or "None"
            summary_issues = (
                f"**Missing Requirements:**\n{missing}\n\n"
                f"**Citation Problems:**\n{cit_probs}\n\n"
                f"**Citation Warnings (Unverified / Unsupported):**\n{cit_warns}\n\n"
                f"**Claims Requiring Human Review:**\n{claims_md}\n\n"
                f"**Contradictions:**\n{contradictions}"
            )
            return html_card, rubric_html, safety_html, summary_issues
        except Exception as e:
            return f"<div class='safety-banner'>Error: {html.escape(str(e))}</div>", "", "", ""

    def _approve_review(eid: str | None, reviewer: str, comments: str):
        if not eid:
            return "Select an execution first."
        if len((reviewer or "").strip()) < 2:
            return "**Enter your name and role** before approving. The decision is recorded against it."
        try:
            out = api.approve_execution(eid, reviewer.strip(), comments or "Approved via dashboard")
            return f"**Approved:** {out['message']}"
        except Exception as e:
            return f"**Error:** {e}"

    def _reject_review(eid: str | None, reviewer: str, comments: str):
        if not eid:
            return "Select an execution first."
        if len((reviewer or "").strip()) < 2 or not (comments or "").strip():
            return "**Enter your name and a reason** before rejecting."
        try:
            out = api.reject_execution(eid, reviewer.strip(), comments.strip())
            return f"**Rejected:** {out['message']}"
        except Exception as e:
            return f"**Error:** {e}"

    def _render_sop_input_history_html(items: list[dict], compact: bool = False) -> str:
        if compact:
            rows = [
                [
                    f"<code>#{h['id']}</code>",
                    _ts(h["entered_at"]),
                    _badge("RUNNING" if h.get("action") == "run" else "COMPLETED", str(h.get("action") or "created").upper()),
                    f"<code>{html.escape(h['execution_id'])}</code>" if h.get("execution_id") else "-",
                    html.escape(h["project_name"]),
                    html.escape(h["sop_title"]),
                    html.escape(h["organization_type"]),
                    html.escape(h.get("jurisdiction") or "UNSPECIFIED"),
                ]
                for h in items
            ]
            return _render_table_html(
                ["Entry", "Entered At", "Action", "Execution ID", "Project Name", "SOP Title", "Organization", "Jurisdiction"],
                rows,
                "No SOP data entries recorded yet. Submit the form above to record history.",
            )
        rows = [
            [
                f"<code>#{h['id']}</code>",
                _ts(h["entered_at"]),
                _badge("RUNNING" if h.get("action") == "run" else "COMPLETED", str(h.get("action") or "created").upper()),
                f"<code>{html.escape(h['execution_id'])}</code>" if h.get("execution_id") else "-",
                html.escape(h["project_name"]),
                html.escape(h["sop_title"]),
                html.escape(h["organization_type"]),
                html.escape(h.get("jurisdiction") or "UNSPECIFIED"),
                html.escape((h.get("sop_scope") or "")[:140]),
                html.escape(", ".join(h.get("roles") or [])),
                html.escape(", ".join(h.get("required_chapters") or [])),
                html.escape(f"{h.get('provider', '')} / {h.get('model', '')}"),
                _badge(h.get("output_format") or "all"),
            ]
            for h in items
        ]
        return _render_table_html(
            [
                "Entry", "Entered At", "Action", "Execution ID", "Project Name", "SOP Title",
                "Organization", "Jurisdiction", "SOP Scope", "Roles", "Chapters", "Provider / Model", "Format",
            ],
            rows,
            "No SOP data entries recorded yet.",
        )

    def _load_sop_history(compact: bool = False):
        try:
            items = api.list_sop_history()
            choices = [
                (f"#{h['id']} — {h['project_name']} ({str(h['entered_at'])[:16].replace('T', ' ')})", str(h["id"]))
                for h in items
            ]
            return _render_sop_input_history_html(items, compact=compact), gr.update(choices=choices, value=choices[0][1] if choices else None)
        except Exception as e:
            return f"<div class='safety-banner'>Error loading SOP data history: {html.escape(str(e))}</div>", gr.update()

    def _load_sop_entry_into_form(entry_id: str | None):
        if not entry_id:
            return (gr.skip(),) * 13 + ("Select an entry from history first.",)
        try:
            items = api.list_sop_history(limit=500)
            entry = next((h for h in items if str(h["id"]) == str(entry_id)), None)
            if not entry:
                return (gr.skip(),) * 13 + (f"Entry `#{entry_id}` not found.",)
            return (
                entry.get("project_name", ""),
                entry.get("sop_title", ""),
                entry.get("organization_type", ""),
                entry.get("target_audience", ""),
                entry.get("jurisdiction", "UNSPECIFIED"),
                entry.get("sop_scope", ""),
                entry.get("required_chapters") or [c[1] for c in CHAPTER_CHOICES],
                entry.get("additional_requirements", ""),
                ", ".join(entry.get("roles") or []),
                entry.get("provider", "mock"),
                entry.get("model", "mock-deterministic-v1"),
                entry.get("output_format", "all"),
                bool(entry.get("mock_mode", True)),
                f"Loaded SOP entry `#{entry['id']}` (`{entry['project_name']}`) into the form.",
            )
        except Exception as e:
            return (gr.skip(),) * 13 + (f"**Error:** {e}",)

    def _load_history():
        try:
            runs = api.list_executions()
            rows = [
                [
                    f"<code>{html.escape(r['run_id'])}</code>",
                    html.escape(r["project_id"]),
                    html.escape(r.get("sop_title") or r["scenario_id"]),
                    _badge(r["provider"]),
                    html.escape(r["model"]),
                    _badge(r["status"]),
                    _badge(r.get("human_review_status", "PENDING")),
                    _ts(r["started_at"]),
                    _ts((r.get("finished_at") or "-")),
                ]
                for r in runs
            ]
            table_html = _render_table_html(
                ["Execution ID", "Project", "SOP Title", "Provider", "Model", "Status", "Human Review", "Started", "Finished"],
                rows,
                "No historical executions found in SQLite.",
            )
            sop_items = api.list_sop_history()
            sop_html = _render_sop_input_history_html(sop_items, compact=False)
            return table_html, gr.update(choices=[r["run_id"] for r in runs]), sop_html
        except Exception as e:
            return f"<div class='safety-banner'>Error: {html.escape(str(e))}</div>", gr.update(), ""

    def _resume_run(eid: str | None):
        if not eid:
            return "Select an execution first."
        try:
            res = api.resume_execution(eid)
            return f"Resumed execution `{res['execution_id']}`."
        except Exception as e:
            return f"**Cannot resume:** {e}"

    def _download_exec_report(eid: str | None):
        if not eid:
            return None
        try:
            return api.download_execution_report_to_temp(eid)
        except Exception:
            return None

    def _download_audit_report(eid: str | None):
        if not eid:
            return None
        try:
            return api.download_audit_report_to_temp(eid)
        except Exception:
            return None

    def _load_versions(eid: str | None):
        if not eid:
            return "<div class='progress-wrap' style='color:var(--muted)'>Select an execution to inspect saved SOP versions.</div>", gr.update(choices=[], value=None)
        try:
            versions = api.list_sop_versions(eid)
            rows = [
                [
                    f"<code>v{v['version_number']}</code>",
                    html.escape(v.get("label") or ""),
                    f"<strong>{v.get('avg_rubric_score', 0.0)}%</strong>",
                    f"{v.get('validation_score', 0.0)}%",
                    _badge("PASS" if v.get("audit_verdict") == "APPROVED" else "MUTED", v.get("audit_verdict") or "SAVED"),
                    str(v.get("chapter_count", 0)),
                    _ts(v.get("created_at", "")),
                ]
                for v in versions
            ]
            html_tbl = _render_table_html(
                ["Version", "Label", "Avg Rubric", "Validation", "Audit Verdict", "Chapters", "Saved At"],
                rows,
                "No saved SOP version snapshots recorded for this execution yet.",
            )
            choices = [(f"v{v['version_number']} — {v.get('label', '')} (Rubric {v.get('avg_rubric_score', 0.0)}%)", str(v["version_number"])) for v in versions]
            return html_tbl, gr.update(choices=choices, value=choices[0][1] if choices else None)
        except Exception as e:
            return f"<div class='safety-banner'>Error loading versions: {html.escape(str(e))}</div>", gr.update()

    def _restore_version(eid: str | None, ver_str: str | None):
        if not eid or not ver_str:
            return "Select an execution and a saved version first."
        try:
            res = api.restore_sop_version(eid, int(ver_str))
            return f"**Restored:** {res.get('message', '')}"
        except Exception as e:
            return f"**Restore failed:** {e}"

    def _load_settings():
        try:
            s = api.get_settings()
            key_badge = "Configured in environment (hidden)" if s["api_key_configured"] else "Not set in environment"
            return (
                s["provider"],
                s["model"],
                s["api_key_env"],
                key_badge,
                s["mock_mode"],
                s["retry_max_attempts"],
                s["retry_backoff_seconds"],
                s["logging_level"],
                s["database_path"],
                s["qa_run_tests"],
                "",
            )
        except Exception as e:
            return "mock", "mock-deterministic-v1", "GEMINI_API_KEY", "Unknown", True, 3, 0.0, "INFO", "", False, f"Error: {e}"

    def _save_settings(provider, model, api_key_env, mock_mode, max_retries, backoff, log_level, qa_tests):
        try:
            s = api.update_settings(
                {
                    "provider": provider,
                    "model": model,
                    "api_key_env": api_key_env,
                    "mock_mode": bool(mock_mode),
                    "retry_max_attempts": int(max_retries),
                    "retry_backoff_seconds": float(backoff),
                    "logging_level": log_level,
                    "qa_run_tests": bool(qa_tests),
                }
            )
            key_badge = "Configured in environment (hidden)" if s["api_key_configured"] else "Not set in environment"
            return _topbar(None), key_badge, "Settings saved cleanly (API keys are read from environment variables only and never exposed)."
        except Exception as e:
            return _topbar(None), gr.update(), f"**Error saving settings:** {e}"

    def _test_connection():
        try:
            res = api.test_connection()
            prefix = "✓" if res.get("ok") else "✕"
            return f"**{prefix} {res.get('message', '')}**"
        except Exception as e:
            return f"**✕ Connection test error:** {e}"

    def _on_provider_change(provider_val: str):
        if provider_val == "gemini":
            return "gemini-3.5-flash-lite", False
        if provider_val == "openrouter":
            return "deepseek/deepseek-chat", False
        return "mock-deterministic-v1", True

    def _on_mock_toggle(mock_val: bool, current_provider: str):
        if mock_val:
            return "mock", "mock-deterministic-v1"

        target = "gemini" if current_provider == "mock" else current_provider
        default_model = "deepseek/deepseek-chat" if target == "openrouter" else "gemini-3.5-flash-lite"
        return target, default_model

    with gr.Blocks(title="Crisis SOP Studio — Multi-Agent Pipeline", fill_width=True, analytics_enabled=False) as demo:
        with gr.Row(equal_height=False):
            # Sidebar Navigation
            with gr.Column(scale=1, min_width=255, elem_classes=["sidebar-panel"]):
                gr.HTML(
                    """
                    <div class="brand-box">
                      <div class="brand-title">Crisis SOP Studio</div>
                      <div class="brand-sub">Draft procedures, reviewed by people</div>
                    </div>
                    """
                )
                nav_buttons: list[gr.Button] = []
                for idx, (_, label) in enumerate(PAGES):
                    btn = gr.Button(
                        label,
                        elem_classes=["nav-btn", "nav-btn-active" if idx == 0 else ""],
                        size="sm",
                    )
                    nav_buttons.append(btn)

                gr.HTML("<div style='height:12px'></div>")
                global_eid = gr.Dropdown(label="Active Execution", choices=[], allow_custom_value=True)
                refresh_all_btn = gr.Button("Refresh workspace", variant="secondary", size="sm")
                gr.HTML(
                    """
                    <div class="sidebar-note">
                      <strong>Not an emergency service.</strong> Output is draft guidance for qualified human review. Use synthetic scenarios only.
                    </div>
                    """
                )

            # Main Content Area
            with gr.Column(scale=4):
                topbar_html = gr.HTML()

                # 1. Dashboard
                with gr.Column(visible=True) as page_dashboard:
                    with gr.Row():
                        gr.Markdown("## Executive Overview")
                        dash_refresh = gr.Button("↻ Refresh", size="sm", variant="secondary", scale=0, min_width=170)
                    dash_kpis = gr.HTML()
                    gr.Markdown("### Latest Pipeline Executions")
                    dash_table_html = gr.HTML()

                # 2. Create SOP Project
                with gr.Column(visible=False) as page_create:
                    gr.Markdown("## Create SOP Project")
                    with gr.Row():
                        with gr.Column(scale=2, elem_classes=["saas-card"]):
                            gr.Markdown("### Scenario & Governance Scope")
                            c_proj_name = gr.Textbox(label="Project Name", value="Synthetic Campus Wellbeing Response")
                            c_sop_title = gr.Textbox(label="SOP Title", value="Mental Wellness Crisis Response SOP — Campus Edition")
                            with gr.Row():
                                c_org_type = gr.Textbox(label="Organization Type", value="University student wellbeing service")
                                c_jurisdiction = gr.Textbox(label="Jurisdiction", value="UNSPECIFIED")
                            c_audience = gr.Textbox(
                                label="Target Audience",
                                value="Residential advisors, wellbeing leads, and designated escalation responders",
                            )
                            c_scope = gr.Textbox(
                                label="SOP Scope",
                                lines=3,
                                value="Operational response guidance for synthetic student mental wellness scenarios. Excludes diagnosis or treatment.",
                            )
                            c_roles = gr.Textbox(
                                label="Organizational Roles (comma-separated)",
                                value="Residential advisor, Wellbeing lead, Dean of students",
                            )
                            c_chapters = gr.CheckboxGroup(
                                label="Required Chapters",
                                choices=CHAPTER_CHOICES,
                                value=[c[1] for c in CHAPTER_CHOICES],
                            )
                            c_extra = gr.Textbox(label="Additional Requirements", lines=2, placeholder="Optional synthetic operational constraints...")

                        with gr.Column(scale=1, elem_classes=["saas-card"]):
                            gr.Markdown("### Execution Engine")
                            c_provider = gr.Dropdown(label="LLM Provider", choices=["mock", "gemini", "openrouter"], value="mock")
                            c_model = gr.Textbox(label="Model", value="mock-deterministic-v1")
                            c_format = gr.Dropdown(label="Output Format", choices=["all", "markdown", "json", "pdf"], value="all")
                            c_mock = gr.Checkbox(label="Mock Mode (Offline, No API Key)", value=True)
                            c_hr = gr.Checkbox(label="Require Qualified Human Review Gate", value=True)
                            generate_btn = gr.Button("Generate SOP", variant="primary", size="lg")
                            create_status = gr.Markdown("")
                            gr.HTML("<div style='height:10px;border-bottom:1px solid var(--line);margin:10px 0'></div>")
                            gr.Markdown("### Quick-Run Existing Project")
                            existing_proj_dd = gr.Dropdown(label="Seeded / Saved Project", choices=[])
                            run_existing_btn = gr.Button("Run Selected Project", variant="secondary")

                    with gr.Column(elem_classes=["saas-card"]):
                        with gr.Row():
                            gr.Markdown("### Entered SOP Data History")
                            create_hist_refresh = gr.Button("↻ Refresh Entries", size="sm", variant="secondary", scale=0, min_width=170)
                        with gr.Row():
                            create_hist_dd = gr.Dropdown(label="Saved SOP Entry", choices=[], scale=3)
                            load_entry_btn = gr.Button("Load into Form", variant="secondary", scale=1)
                        create_hist_table_html = gr.HTML()

                # 3. Agent Execution Monitor
                with gr.Column(visible=False) as page_monitor:
                    with gr.Row():
                        gr.Markdown("## Agent Execution Monitor")
                        mon_refresh = gr.Button("↻ Refresh Monitor", size="sm", variant="secondary", scale=0, min_width=170)
                    mon_progress = gr.HTML()
                    gr.Markdown("### Agent Telemetry")
                    mon_agents_html = gr.HTML()
                    with gr.Row():
                        with gr.Column(scale=2):
                            gr.Markdown("### Structured Execution Logs")
                            mon_logs_html = gr.HTML()
                        with gr.Column(scale=1, elem_classes=["saas-card"]):
                            gr.Markdown("### Escalations & Alerts")
                            mon_escalations = gr.Markdown("No active escalations.")

                # 4. Research and Evidence
                with gr.Column(visible=False) as page_research:
                    with gr.Row():
                        gr.Markdown("## Research & Evidence Registry")
                        res_refresh = gr.Button("↻ Refresh Sources", size="sm", variant="secondary", scale=0, min_width=170)
                    gr.HTML(
                        "<div class='safety-banner' style='margin-bottom:12px'>"
                        "<strong>Strict Citation Policy:</strong> Sources are never fabricated or automatically verified. "
                        "Every AI-discovered source remains <code>UNVERIFIED</code> until an authorised human reviewer inspects the actual source document, "
                        "confirms the direct deep URL and exact provision, and records explicit confirmation. "
                        "URL accessibility alone does not verify a source. AI-generated SOP content is not legal advice or clinical approval."
                        "</div>"
                    )
                    res_kpis = gr.HTML()
                    res_table_html = gr.HTML()

                    with gr.Column(elem_classes=["saas-card"]):
                        gr.Markdown("### Human Source Verification & Review")
                        with gr.Row():
                            src_select_dd = gr.Dropdown(label="Select Source to Review", choices=[], allow_custom_value=False)
                            src_reviewer = gr.Textbox(label="Human Reviewer Name / Identifier", placeholder="e.g. A. Rahman, Clinical & Legal Reviewer")
                        with gr.Row():
                            src_url = gr.Textbox(label="Direct Document URL (deep link, not homepage)", placeholder="https://...")
                            src_provision = gr.Textbox(label="Confirmed Exact Provision / Section / Page", placeholder="e.g. Module DEP, pp. 19-24")
                        with gr.Row():
                            src_version = gr.Textbox(label="Document Version / Edition", placeholder="e.g. Version 2.0")
                            src_jurisdiction = gr.Textbox(label="Jurisdiction", placeholder="e.g. international or India")
                            src_pub_date = gr.Textbox(label="Publication Date / Year", placeholder="e.g. 2016")
                        src_not_landing = gr.Checkbox(
                            label="Direct URL confirmed (this URL links directly to the actual document, not an organisation homepage/landing page)",
                            value=False,
                        )
                        src_legal_confirmed = gr.Checkbox(
                            label="Legal source review confirmed (jurisdiction, legal authority, currency/amendments, and exact statutory section verified by human reviewer)",
                            value=False,
                        )
                        src_explicit_confirm = gr.Checkbox(
                            label="Explicit human confirmation: I opened the source document and verified that the exact provision supports the associated SOP claim",
                            value=False,
                        )
                        src_notes = gr.Textbox(label="Human Review Notes / Rejection Reason", lines=2, placeholder="Record verification details, amendment/currency checks, or reason for rejection...")
                        with gr.Row():
                            src_verify_btn = gr.Button("✓ Confirm & Mark Verified", variant="primary")
                            src_reject_btn = gr.Button("✕ Reject Source", variant="stop")
                            src_unverify_btn = gr.Button("↺ Retain / Reset Unverified", variant="secondary")
                        src_action_msg = gr.Markdown("")

                    gr.Markdown("### Source Verification Audit History (SQLite)")
                    res_history_html = gr.HTML()

                # 5. SOP Document Preview
                with gr.Column(visible=False) as page_preview:
                    with gr.Row():
                        gr.Markdown("## SOP Document Preview & Export")
                        prev_refresh = gr.Button("↻ Load Document", size="sm", variant="secondary", scale=0, min_width=170)
                    gr.HTML(
                        "<div class='safety-banner' style='margin-bottom:12px'>"
                        "<strong>Disclaimer:</strong> AI-generated SOP content is draft operational guidance for qualified human review. "
                        "It is not legal advice or clinical approval. Claims relying on <code>UNVERIFIED</code> sources require human verification."
                        "</div>"
                    )
                    prev_header_html = gr.HTML()
                    with gr.Row():
                        dl_md_btn = gr.Button("⬇ Export Markdown (.md)", variant="secondary")
                        dl_json_btn = gr.Button("⬇ Export JSON (.json)", variant="secondary")
                        dl_pdf_btn = gr.Button("⬇ Export PDF (.pdf)", variant="primary")
                    dl_file = gr.File(label="Exported File", interactive=False)
                    prev_download_msg = gr.Markdown("")
                    with gr.Accordion("Saved SOP Versions (JSON) & Restore Previous Data", open=False):
                        with gr.Row():
                            ver_dd = gr.Dropdown(label="Select Saved Version", choices=[], scale=3)
                            ver_refresh_btn = gr.Button("↻ Refresh Versions", variant="secondary", scale=1)
                            ver_restore_btn = gr.Button("↺ Restore Selected Version", variant="primary", scale=1)
                        ver_msg = gr.Markdown("")
                        ver_table_html = gr.HTML()
                    with gr.Tabs():
                        with gr.Tab("Rendered Document"):
                            prev_md = gr.Markdown(elem_classes=["sop-reader"])
                        with gr.Tab("Source Citations"):
                            prev_citations_html = gr.HTML()
                        with gr.Tab("Checklists Summary"):
                            prev_checklists_html = gr.HTML()
                        with gr.Tab("Structured JSON"):
                            prev_json = gr.Code(language="json")

                # 6. Validation and Safety Review
                with gr.Column(visible=False) as page_review:
                    with gr.Row():
                        gr.Markdown("## Validation & Safety Review")
                        rev_refresh = gr.Button("↻ Load Review Data", size="sm", variant="secondary", scale=0, min_width=170)
                    gr.HTML(
                        "<div class='safety-banner' style='margin-bottom:12px'>"
                        "<strong>Disclaimer:</strong> AI-generated SOP content is not legal advice or clinical approval. "
                        "Verify cited sources in the Research &amp; Evidence tab before approving."
                        "</div>"
                    )
                    rev_summary_html = gr.HTML()
                    with gr.Row():
                        with gr.Column(scale=2):
                            gr.Markdown("### Chapter Rubric Results")
                            rev_rubric_html = gr.HTML()
                            gr.Markdown("### Safety Pattern & Structure Flags")
                            rev_safety_html = gr.HTML()
                        with gr.Column(scale=1, elem_classes=["saas-card"]):
                            gr.Markdown("### Requirements, Citations & Contradictions")
                            rev_issues = gr.Markdown("")
                            gr.HTML("<div style='height:8px;border-bottom:1px solid var(--line);margin:10px 0'></div>")
                            gr.Markdown("### Qualified Human Decision")
                            rev_reviewer = gr.Textbox(label="Reviewer name and role", placeholder="e.g. A. Rahman, Clinical safety lead")
                            rev_comments = gr.Textbox(label="Reviewer Comments", lines=3, placeholder="Enter verification notes or rejection reason...")
                            with gr.Row():
                                approve_btn = gr.Button("✓ Approve SOP", variant="primary")
                                reject_btn = gr.Button("✕ Reject SOP", variant="stop")
                            rev_action_msg = gr.Markdown("")

                # 7. Execution History
                with gr.Column(visible=False) as page_history:
                    with gr.Row():
                        gr.Markdown("## Execution History (SQLite)")
                        hist_refresh = gr.Button("↻ Refresh History", size="sm", variant="secondary", scale=0, min_width=170)
                    hist_table_html = gr.HTML()
                    with gr.Row():
                        hist_resume_btn = gr.Button("↻ Resume Selected Execution", variant="primary")
                        hist_report_btn = gr.Button("⬇ Download Execution Report (.json)", variant="secondary")
                        hist_audit_btn = gr.Button("⬇ Download audit.json", variant="secondary")
                    hist_msg = gr.Markdown("")
                    hist_report_file = gr.File(label="Execution Report", interactive=False)
                    gr.Markdown("### SOP Data Entry History (User-Entered Inputs)")
                    sop_hist_table_html = gr.HTML()

                # 8. Settings
                with gr.Column(visible=False) as page_settings:
                    gr.Markdown("## Platform Settings")
                    with gr.Row():
                        with gr.Column(elem_classes=["saas-card"]):
                            gr.Markdown("### LLM Provider & Credentials (Gemini API)")
                            set_provider = gr.Dropdown(label="Default LLM Provider", choices=["mock", "gemini", "openrouter"], value="mock")
                            set_model = gr.Textbox(label="Model", value="gemini-3.5-flash-lite")
                            set_env = gr.Textbox(label="API Key Environment Variable", value="GEMINI_API_KEY")
                            set_key_status = gr.Textbox(label="Environment Key Status (Never Exposed)", interactive=False)
                        with gr.Column(elem_classes=["saas-card"]):
                            gr.Markdown("### Orchestration, Logging & Database")
                            set_mock = gr.Checkbox(label="Mock Mode Enabled", value=True)
                            set_retries = gr.Number(label="Retry Max Attempts", value=3, precision=0)
                            set_backoff = gr.Number(label="Retry Backoff Seconds", value=0.0)
                            set_log_level = gr.Dropdown(label="Logging Level", choices=["DEBUG", "INFO", "WARNING", "ERROR"], value="INFO")
                            set_db_path = gr.Textbox(label="SQLite Database Path", interactive=False)
                            set_qa_tests = gr.Checkbox(label="Run Automated Tests in QA Agent", value=False)
                    with gr.Row():
                        save_settings_btn = gr.Button("Save Settings", variant="primary")
                        test_conn_btn = gr.Button("Test API / Gemini Connection", variant="secondary")
                    settings_msg = gr.Markdown("")

        page_cols = [
            page_dashboard, page_create, page_monitor, page_research,
            page_preview, page_review, page_history, page_settings,
        ]

        def _switch_page(target_idx: int):
            vis = [gr.update(visible=(i == target_idx)) for i in range(len(page_cols))]
            cls = _nav_updates(target_idx)
            return (*vis, *cls)

        settings_outputs = [
            set_provider, set_model, set_env, set_key_status, set_mock,
            set_retries, set_backoff, set_log_level, set_db_path, set_qa_tests, settings_msg,
        ]
        for idx, btn in enumerate(nav_buttons):
            ev = btn.click(fn=lambda i=idx: _switch_page(i), outputs=[*page_cols, *nav_buttons])
            if idx == 1:
                ev.then(fn=lambda: _load_sop_history(compact=True), outputs=[create_hist_table_html, create_hist_dd])
            elif idx == 6:
                ev.then(fn=_load_history, outputs=[hist_table_html, global_eid, sop_hist_table_html])
            elif idx == 7:
                ev.then(fn=_load_settings, outputs=settings_outputs)

        demo.load(fn=_load_dashboard, inputs=[global_eid], outputs=[topbar_html, dash_kpis, dash_table_html, global_eid, existing_proj_dd])

        dash_refresh.click(fn=_load_dashboard, inputs=[global_eid], outputs=[topbar_html, dash_kpis, dash_table_html, global_eid, existing_proj_dd])
        refresh_all_btn.click(fn=_load_dashboard, inputs=[global_eid], outputs=[topbar_html, dash_kpis, dash_table_html, global_eid, existing_proj_dd])

        generate_btn.click(
            fn=_create_and_run,
            inputs=[
                c_proj_name, c_sop_title, c_org_type, c_audience, c_jurisdiction, c_scope,
                c_chapters, c_extra, c_roles, c_provider, c_model, c_format, c_mock, c_hr,
            ],
            outputs=[topbar_html, create_status, global_eid, page_create, page_monitor, *nav_buttons],
        ).then(
            fn=_load_monitor, inputs=[global_eid], outputs=[topbar_html, mon_progress, mon_agents_html, mon_logs_html, mon_escalations]
        ).then(
            fn=lambda: _load_sop_history(compact=True), outputs=[create_hist_table_html, create_hist_dd]
        )

        run_existing_btn.click(
            fn=_run_existing_project,
            inputs=[existing_proj_dd, c_hr],
            outputs=[topbar_html, create_status, global_eid, page_create, page_monitor, *nav_buttons],
        ).then(
            fn=_load_monitor, inputs=[global_eid], outputs=[topbar_html, mon_progress, mon_agents_html, mon_logs_html, mon_escalations]
        ).then(
            fn=lambda: _load_sop_history(compact=True), outputs=[create_hist_table_html, create_hist_dd]
        )

        create_hist_refresh.click(fn=lambda: _load_sop_history(compact=True), outputs=[create_hist_table_html, create_hist_dd])
        load_entry_btn.click(
            fn=_load_sop_entry_into_form,
            inputs=[create_hist_dd],
            outputs=[
                c_proj_name, c_sop_title, c_org_type, c_audience, c_jurisdiction, c_scope,
                c_chapters, c_extra, c_roles, c_provider, c_model, c_format, c_mock, create_status,
            ],
        )

        research_outputs = [
            res_kpis,
            res_table_html,
            src_select_dd,
            src_url,
            src_provision,
            src_version,
            src_jurisdiction,
            src_pub_date,
            src_not_landing,
            src_legal_confirmed,
            src_explicit_confirm,
            res_history_html,
        ]
        source_form_outputs = [
            src_url,
            src_provision,
            src_version,
            src_jurisdiction,
            src_pub_date,
            src_not_landing,
            src_legal_confirmed,
            src_explicit_confirm,
        ]

        timer = gr.Timer(value=5.0, active=False)

        def _load_execution_views(eid: str | None):
            """Load all execution-dependent tabs in one round trip and fetch results once."""
            mon_out = _load_monitor(eid)
            res = None
            is_live = False
            if eid:
                try:
                    res = api.get_results(eid)
                    is_live = res.get("status") not in ("COMPLETED", "FAILED", "REJECTED")
                except Exception:
                    res = None
            res_out = _load_research(eid, res=res)
            prev_out = _load_preview(eid, res=res)
            rev_out = _load_review(eid, res=res)
            return (*mon_out, *res_out, *prev_out, *rev_out, gr.update(active=is_live))

        global_eid.change(
            fn=_load_execution_views,
            inputs=[global_eid],
            outputs=[
                topbar_html, mon_progress, mon_agents_html, mon_logs_html, mon_escalations,
                *research_outputs,
                prev_header_html, prev_md, prev_citations_html, prev_checklists_html, prev_json,
                rev_summary_html, rev_rubric_html, rev_safety_html, rev_issues,
                timer,
            ],
        )

        mon_refresh.click(fn=_load_monitor, inputs=[global_eid], outputs=[topbar_html, mon_progress, mon_agents_html, mon_logs_html, mon_escalations])
        res_refresh.click(fn=_load_research, inputs=[global_eid, src_select_dd], outputs=research_outputs)
        src_select_dd.change(fn=_on_select_source, inputs=[global_eid, src_select_dd], outputs=source_form_outputs)

        source_review_inputs = [
            global_eid, src_select_dd, src_reviewer, src_notes, src_explicit_confirm,
            src_url, src_provision, src_version, src_jurisdiction, src_pub_date,
            src_not_landing, src_legal_confirmed,
        ]

        def _verify_source_btn(e, s, r, n, ec, u, p, v, j, d, nl, lc):
            return _review_source(e, s, "verified", r, n, ec, u, p, v, j, d, nl, lc)

        def _reject_source_btn(e, s, r, n, ec, u, p, v, j, d, nl, lc):
            return _review_source(e, s, "rejected", r, n, ec, u, p, v, j, d, nl, lc)

        def _unverify_source_btn(e, s, r, n, ec, u, p, v, j, d, nl, lc):
            return _review_source(e, s, "unverified", r, n, ec, u, p, v, j, d, nl, lc)

        src_verify_btn.click(
            fn=_verify_source_btn,
            inputs=source_review_inputs,
            outputs=[src_action_msg],
        ).then(fn=_load_research, inputs=[global_eid, src_select_dd], outputs=research_outputs).then(
            fn=_load_preview, inputs=[global_eid], outputs=[prev_header_html, prev_md, prev_citations_html, prev_checklists_html, prev_json]
        )
        src_reject_btn.click(
            fn=_reject_source_btn,
            inputs=source_review_inputs,
            outputs=[src_action_msg],
        ).then(fn=_load_research, inputs=[global_eid, src_select_dd], outputs=research_outputs).then(
            fn=_load_preview, inputs=[global_eid], outputs=[prev_header_html, prev_md, prev_citations_html, prev_checklists_html, prev_json]
        )
        src_unverify_btn.click(
            fn=_unverify_source_btn,
            inputs=source_review_inputs,
            outputs=[src_action_msg],
        ).then(fn=_load_research, inputs=[global_eid, src_select_dd], outputs=research_outputs).then(
            fn=_load_preview, inputs=[global_eid], outputs=[prev_header_html, prev_md, prev_citations_html, prev_checklists_html, prev_json]
        )
        prev_refresh.click(fn=_load_preview, inputs=[global_eid], outputs=[prev_header_html, prev_md, prev_citations_html, prev_checklists_html, prev_json])
        rev_refresh.click(fn=_load_review, inputs=[global_eid], outputs=[rev_summary_html, rev_rubric_html, rev_safety_html, rev_issues])
        hist_refresh.click(fn=_load_history, outputs=[hist_table_html, global_eid, sop_hist_table_html])

        dl_md_btn.click(fn=lambda e: _download_doc(e, "markdown"), inputs=[global_eid], outputs=[dl_file, prev_download_msg])
        dl_json_btn.click(fn=lambda e: _download_doc(e, "json"), inputs=[global_eid], outputs=[dl_file, prev_download_msg])
        dl_pdf_btn.click(fn=lambda e: _download_doc(e, "pdf"), inputs=[global_eid], outputs=[dl_file, prev_download_msg])
        ver_refresh_btn.click(fn=_load_versions, inputs=[global_eid], outputs=[ver_table_html, ver_dd])
        ver_restore_btn.click(fn=_restore_version, inputs=[global_eid, ver_dd], outputs=[ver_msg]).then(
            fn=_load_versions, inputs=[global_eid], outputs=[ver_table_html, ver_dd]
        ).then(
            fn=_load_preview, inputs=[global_eid], outputs=[prev_header_html, prev_md, prev_citations_html, prev_checklists_html, prev_json]
        )

        approve_btn.click(fn=_approve_review, inputs=[global_eid, rev_reviewer, rev_comments], outputs=[rev_action_msg]).then(
            fn=_load_monitor, inputs=[global_eid], outputs=[topbar_html, mon_progress, mon_agents_html, mon_logs_html, mon_escalations]
        ).then(fn=_load_review, inputs=[global_eid], outputs=[rev_summary_html, rev_rubric_html, rev_safety_html, rev_issues])
        reject_btn.click(fn=_reject_review, inputs=[global_eid, rev_reviewer, rev_comments], outputs=[rev_action_msg]).then(
            fn=_load_review, inputs=[global_eid], outputs=[rev_summary_html, rev_rubric_html, rev_safety_html, rev_issues]
        ).then(fn=_load_monitor, inputs=[global_eid], outputs=[topbar_html, mon_progress, mon_agents_html, mon_logs_html, mon_escalations])

        hist_resume_btn.click(fn=_resume_run, inputs=[global_eid], outputs=[hist_msg]).then(fn=_load_history, outputs=[hist_table_html, global_eid, sop_hist_table_html]).then(
            fn=_load_monitor, inputs=[global_eid], outputs=[topbar_html, mon_progress, mon_agents_html, mon_logs_html, mon_escalations]
        ).then(fn=lambda: gr.update(active=True), outputs=[timer])
        hist_report_btn.click(fn=_download_exec_report, inputs=[global_eid], outputs=[hist_report_file])
        hist_audit_btn.click(fn=_download_audit_report, inputs=[global_eid], outputs=[hist_report_file])

        save_settings_btn.click(
            fn=_save_settings,
            inputs=[set_provider, set_model, set_env, set_mock, set_retries, set_backoff, set_log_level, set_qa_tests],
            outputs=[topbar_html, set_key_status, settings_msg],
        )
        test_conn_btn.click(fn=_test_connection, outputs=[settings_msg])

        c_provider.input(fn=_on_provider_change, inputs=[c_provider], outputs=[c_model, c_mock])
        c_mock.input(fn=_on_mock_toggle, inputs=[c_mock, c_provider], outputs=[c_provider, c_model])
        set_provider.input(fn=_on_provider_change, inputs=[set_provider], outputs=[set_model, set_mock])

        def _poll(eid: str | None):
            """Refresh only while a run can still change; pause the timer once terminal."""
            try:
                if not eid or api.get_status(eid).get("status") in ("COMPLETED", "FAILED", "REJECTED"):
                    return (gr.skip(),) * 5 + (gr.update(active=False),)
            except Exception:
                return (gr.skip(),) * 5 + (gr.update(active=False),)
            return (*_load_monitor(eid), gr.update(active=True))

        timer.tick(fn=_poll, inputs=[global_eid], outputs=[topbar_html, mon_progress, mon_agents_html, mon_logs_html, mon_escalations, timer])

    return demo


def mount_ui(fastapi_app, path: str = "/"):
    """Mount Gradio Blocks onto FastAPI, communicating through ASGI HTTP transport."""
    import tempfile
    from pathlib import Path

    dl_dir = Path(tempfile.gettempdir()) / "crisis_sop_downloads"
    dl_dir.mkdir(parents=True, exist_ok=True)
    client = ApiClient(app=fastapi_app)
    blocks = build_ui(client)
    return gr.mount_gradio_app(
        fastapi_app,
        blocks,
        path=path,
        theme=build_theme(),
        css=CUSTOM_CSS,
        head=FONT_HEAD_HTML,
        allowed_paths=[str(dl_dir)],
    )


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--api-url", default="http://127.0.0.1:8000")
    p.add_argument("--port", type=int, default=7860)
    args = p.parse_args()
    blocks = build_ui(ApiClient(base_url=args.api_url))
    blocks.launch(server_name="127.0.0.1", server_port=args.port, theme=build_theme(), css=CUSTOM_CSS, head=FONT_HEAD_HTML)
