import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from config import load_config
from web.server import App, make_handler

from tests.helpers import tmpdir


def call(base, path, body=None):
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if "json" in r.headers["Content-Type"] else raw)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


class WebTests(unittest.TestCase):
    def test_dashboard_runs_pipeline_over_http(self):
        with tmpdir() as tmp:
            cfg = load_config(overrides={"qa": {"run_tests": False}})
            app = App(cfg, db=Path(tmp) / "w.db", out=Path(tmp) / "out")
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{httpd.server_address[1]}"
            try:
                code, page = call(base, "/")
                self.assertEqual(code, 200)
                self.assertIn("Crisis SOP Pipeline", page)
                code, scn = call(base, "/api/scenarios")
                self.assertEqual(len(scn), 3)

                code, r = call(base, "/api/runs", {"scenario_id": "s1-university", "provider": "mock"})
                self.assertEqual(code, 200)
                rid = r["run_id"]
                rep = None
                for _ in range(100):
                    code, rep = call(base, f"/api/runs/{rid}")
                    if code == 200 and rep["status"] != "RUNNING":
                        break
                    time.sleep(0.1)
                self.assertEqual(rep["status"], "COMPLETED")
                self.assertEqual(len(rep["tasks"]), 9)
                code, sop = call(base, f"/api/runs/{rid}/file/SOP.md")
                self.assertEqual(code, 200)
                self.assertIn("REQUIRES QUALIFIED HUMAN REVIEW", sop)
                code, tr = call(base, f"/api/runs/{rid}/transcripts")
                self.assertGreater(len(tr), 10)
                self.assertEqual(call(base, f"/api/runs/{rid}/file/execution.log")[0], 404)  # not whitelisted
                self.assertEqual(call(base, "/api/runs/..%2f..%2fetc")[0], 404)

                bad = {"scenario": {"scenario_id": "x", "name": "Real org", "synthetic": False,
                                    "organisation_type": "a", "jurisdiction": "b", "roles": ["r"]}}
                code, err = call(base, "/api/runs", bad)
                self.assertEqual(code, 400)
                self.assertIn("synthetic", err["error"])
            finally:
                httpd.shutdown()


if __name__ == "__main__":
    unittest.main()
