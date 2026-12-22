from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED


class TaskScheduler:
    """Runs ready tasks concurrently; a task whose dependency failed is never started (blocked)."""

    def __init__(self, graph, max_workers=4):
        self.graph = graph
        self.max_workers = max_workers

    def run(self, execute, done=None):
        done, failed, running = set(done or ()), set(), {}
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            while True:
                for n in self.graph.ready(done, failed | set(running.values())):
                    running[pool.submit(execute, n)] = n
                if not running:
                    break
                finished, _ = wait(list(running), return_when=FIRST_COMPLETED)
                for f in finished:
                    n = running.pop(f)
                    try:
                        ok = bool(f.result())
                    except Exception:
                        ok = False
                    (done if ok else failed).add(n)
        blocked = set(self.graph.nodes) - done - failed
        return done, failed, blocked
