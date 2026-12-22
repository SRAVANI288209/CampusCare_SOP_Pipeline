"""Local web dashboard (stdlib only). Binds to 127.0.0.1. Synthetic scenarios only."""
import copy
import json
import re
import threading
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from config import ROOT, load_config, resolve_path
from orchestrator import AgentManager, StateManager
from orchestrator.dependency_graph import DependencyGraph
from orchestrator.scenario import validate_scenario
from orchestrator.workflow import WORKFLOW
from providers import MockProvider, create_provider

STATIC = Path(__file__).parent / "static"
FILES = {"SOP.md", "release_report.md", "requirements_traceability.md", "agent_reference.md", "test_report.md"}
ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class App:
    def __init__(self, config=None, db=None, out=None):
        self.cfg = config or load_config()
        self.state = StateManager(resolve_path(db or self.cfg["paths"]["db"]))
        self.out = resolve_path(out or self.cfg["paths"]["outputs"])
        g = DependencyGraph()
        for k, _, d in WORKFLOW:
            g.add(k, d)
        self.levels = g.levels()
        self.scenarios = {}
        for f in sorted((ROOT / "data" / "scenarios").glob("*.json")):
            s = json.loads(f.read_text(encoding="utf-8"))
            self.scenarios[s["scenario_id"]] = s

    def _manager(self, provider, run_tests=False):
        cfg = copy.deepcopy(self.cfg)
        cfg["qa"]["run_tests"] = run_tests
        return AgentManager(provider, self.state, cfg, output_root=self.out)

    def _go(self, mgr, scenario, run_id, resume):
        try:
            mgr.run(scenario, run_id=run_id, resume=resume)
        except Exception as e:  # keep the server alive; surface the error in the run history
            if self.state.get_run(run_id):
                self.state.add_event(run_id, "-", "WEB_ERROR", {"error": str(e)})
                self.state.set_run_status(run_id, "FAILED", finished=True)

    def start(self, body):
        scenario = body.get("scenario") or self.scenarios.get(body.get("scenario_id"))
        if scenario is None:
            raise ValueError("Choose a scenario or paste a custom one.")
        validate_scenario(scenario)
        name = body.get("provider", "mock")
        mgr = self._manager(create_provider(name, self.cfg), bool(body.get("run_tests")))
        run_id = "web-" + uuid.uuid4().hex[:6]
        threading.Thread(target=self._go, args=(mgr, scenario, run_id, False), daemon=True).start()
        return run_id

    def resume(self, run_id):
        run = self.state.get_run(run_id)
        if not run:
            raise LookupError("Unknown run.")
        mgr = self._manager(create_provider(run["provider"], self.cfg))
        threading.Thread(target=self._go, args=(mgr, json.loads(run["scenario_json"]), run_id, True), daemon=True).start()

    def report(self, run_id):
        run = self.state.get_run(run_id)
        if not run:
            return None
        rep = self._manager(MockProvider()).build_report(run_id, self.levels, 0.0).to_dict()
        try:
            end = datetime.fromisoformat(run["finished_at"]) if run["finished_at"] else datetime.now().astimezone()
            rep["totals"]["duration_s"] = round((end - datetime.fromisoformat(run["started_at"])).total_seconds(), 2)
        except Exception:
            pass
        rep["scenario"] = json.loads(run["scenario_json"])["name"]
        return rep


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, payload, ctype="application/json"):
            data = payload if isinstance(payload, bytes) else (
                payload.encode("utf-8") if isinstance(payload, str) else json.dumps(payload).encode("utf-8"))
            self.send_response(code)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype != "application/json" else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _err(self, code, msg):
            self._send(code, {"error": msg})

        def do_GET(self):
            p = self.path.split("?")[0].rstrip("/") or "/"
            parts = p.strip("/").split("/")
            if p == "/":
                return self._send(200, (STATIC / "index.html").read_bytes(), "text/html")
            if p == "/api/scenarios":
                return self._send(200, [{"id": k, "name": v["name"], "jurisdiction": v["jurisdiction"],
                                         "type": v["organisation_type"]} for k, v in app.scenarios.items()])
            if p == "/api/runs":
                return self._send(200, list(reversed(app.state.list_runs())))
            if len(parts) >= 3 and parts[:2] == ["api", "runs"] and ID_RE.match(parts[2]):
                rid = parts[2]
                if len(parts) == 3:
                    rep = app.report(rid)
                    return self._send(200, rep) if rep else self._err(404, "Run not found yet.")
                if len(parts) == 5 and parts[3] == "file" and parts[4] in FILES:
                    f = app.out / rid / parts[4]
                    return self._send(200, f.read_text(encoding="utf-8"), "text/plain") if f.exists() \
                        else self._err(404, "Not available for this run.")
                if len(parts) == 4 and parts[3] == "transcripts":
                    rows = app.state.list_transcripts(rid)
                    return self._send(200, [{k: r[k] for k in ("id", "task_id", "tag", "prompt", "response",
                                             "prompt_tokens", "completion_tokens", "error")} for r in rows])
            return self._err(404, "Not found.")

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                parts = self.path.strip("/").split("/")
                if self.path == "/api/runs":
                    return self._send(200, {"run_id": app.start(body)})
                if len(parts) == 4 and parts[:2] == ["api", "runs"] and parts[3] == "resume" and ID_RE.match(parts[2]):
                    app.resume(parts[2])
                    return self._send(200, {"run_id": parts[2]})
                return self._err(404, "Not found.")
            except LookupError as e:
                return self._err(404, str(e))
            except Exception as e:
                return self._err(400, str(e))

    return H


def serve(host="127.0.0.1", port=8080, open_browser=True, app=None):
    app = app or App()
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    url = f"http://{host}:{httpd.server_address[1]}"
    print(f"Crisis SOP dashboard running at {url}  (Ctrl+C to stop)")
    if open_browser:
        import webbrowser
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()
