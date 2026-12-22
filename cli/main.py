"""Command-line interface: python -m cli.main <command>."""
import argparse
import json
import sys

from config import ROOT, load_config, resolve_path
from database.init_db import init_db
from orchestrator import AgentManager, StateManager, export_transcripts
from orchestrator.scenario import load_scenario
from providers import create_provider

DEFAULT_SCENARIO = ROOT / "data" / "scenarios" / "s1_university.json"


def _build(args):
    cfg = load_config(getattr(args, "config", None))
    if getattr(args, "no_tests", False):
        cfg["qa"]["run_tests"] = False
    if getattr(args, "out", None):
        cfg["paths"]["outputs"] = args.out
    if getattr(args, "db", None):
        cfg["paths"]["db"] = args.db
    name = getattr(args, "provider", None) or cfg["provider"]
    provider = create_provider(name, cfg)
    state = StateManager(resolve_path(cfg["paths"]["db"]))
    return cfg, provider, state


def cmd_run(args):
    cfg, provider, state = _build(args)
    scenario = load_scenario(args.scenario or DEFAULT_SCENARIO)
    report = AgentManager(provider, state, cfg).run(scenario, run_id=args.run_id)
    print(report.to_text())
    return 0 if report.status == "COMPLETED" else 1


def cmd_resume(args):
    cfg, provider, state = _build(args)
    run = state.get_run(args.run_id)
    if not run:
        print(f"unknown run '{args.run_id}'", file=sys.stderr)
        return 2
    report = AgentManager(provider, state, cfg).run(json.loads(run["scenario_json"]), run_id=args.run_id, resume=True)
    print(report.to_text())
    return 0 if report.status == "COMPLETED" else 1


def cmd_status(args):
    cfg, _, state = _build(args)
    run = state.get_run(args.run_id)
    if not run:
        print(f"unknown run '{args.run_id}'", file=sys.stderr)
        return 2
    from orchestrator.dependency_graph import DependencyGraph
    from orchestrator.workflow import WORKFLOW
    g = DependencyGraph()
    for k, _, d in WORKFLOW:
        g.add(k, d)
    m = AgentManager(provider=create_provider("mock", cfg), state=state, config=cfg)
    import time
    print(m.build_report(args.run_id, g.levels(), 0.0).to_text())
    return 0


def cmd_list(args):
    _, _, state = _build(args)
    for r in state.list_runs():
        print(f"{r['run_id']:<28}{r['scenario_id']:<16}{r['provider']:<8}{r['status']:<10}{r['started_at']}")
    return 0


def cmd_export(args):
    cfg, _, state = _build(args)
    for p in export_transcripts(state, args.run_id, resolve_path(cfg["paths"]["ai_log"])):
        print(p)
    return 0


def cmd_initdb(args):
    print(f"initialised {init_db(getattr(args, 'db', None))}")
    return 0


def cmd_demo(args):
    cfg, provider, state = _build(args)
    rc = 0
    for f in sorted((ROOT / "data" / "scenarios").glob("*.json")):
        sc = load_scenario(f)
        rid = f"demo-{sc['scenario_id']}"
        if state.get_run(rid):
            rid += "-" + __import__("uuid").uuid4().hex[:4]
        report = AgentManager(provider, state, cfg).run(sc, run_id=rid)
        print(report.to_text(), "\n")
        rc |= 0 if report.status == "COMPLETED" else 1
    return rc


def cmd_serve(args):
    try:
        import uvicorn
        from api.app import create_app, create_full_app
    except ImportError as e:
        print(f"serve requires fastapi, uvicorn, and gradio: {e}", file=sys.stderr)
        return 2
    app = create_app() if getattr(args, "api_only", False) else create_full_app()
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def cmd_web(args):
    from web.server import serve
    serve(port=args.port, open_browser=not args.no_browser)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="crisis-sop", description="Mental Wellness Crisis Response SOP Pipeline (synthetic scenarios only)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--config"); sp.add_argument("--db"); sp.add_argument("--out")
        sp.add_argument("--provider", choices=["mock", "gemini"])
        sp.add_argument("--no-tests", action="store_true", help="skip the QA agent's test execution")

    sp = sub.add_parser("run", help="run the full pipeline"); common(sp)
    sp.add_argument("--scenario"); sp.add_argument("--run-id"); sp.set_defaults(fn=cmd_run)
    sp = sub.add_parser("resume", help="resume an interrupted/failed run"); common(sp)
    sp.add_argument("--run-id", required=True); sp.set_defaults(fn=cmd_resume)
    sp = sub.add_parser("status", help="show status of a run"); common(sp)
    sp.add_argument("--run-id", required=True); sp.set_defaults(fn=cmd_status)
    sp = sub.add_parser("list-runs"); common(sp); sp.set_defaults(fn=cmd_list)
    sp = sub.add_parser("export-transcripts"); common(sp)
    sp.add_argument("--run-id", required=True); sp.set_defaults(fn=cmd_export)
    sp = sub.add_parser("init-db"); common(sp); sp.set_defaults(fn=cmd_initdb)
    sp = sub.add_parser("demo", help="run all synthetic scenarios"); common(sp); sp.set_defaults(fn=cmd_demo)
    sp = sub.add_parser("serve", help="start FastAPI backend + Gradio dashboard")
    sp.add_argument("--host", default="127.0.0.1"); sp.add_argument("--port", type=int, default=8000)
    sp.add_argument("--api-only", action="store_true", help="serve FastAPI REST API without Gradio UI")
    sp.set_defaults(fn=cmd_serve)
    sp = sub.add_parser("web", help="start the local web dashboard (no extra install)")
    sp.add_argument("--port", type=int, default=8080); sp.add_argument("--no-browser", action="store_true")
    sp.set_defaults(fn=cmd_web)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
