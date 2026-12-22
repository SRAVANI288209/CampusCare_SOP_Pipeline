from schemas.errors import GraphError


class DependencyGraph:
    def __init__(self):
        self.deps = {}  # node -> list of dependencies (insertion ordered)

    @property
    def nodes(self):
        return list(self.deps)

    def add(self, node: str, depends_on=()):
        if node in self.deps:
            raise GraphError(f"duplicate node '{node}'")
        self.deps[node] = list(depends_on)

    def validate(self):
        for n, ds in self.deps.items():
            for d in ds:
                if d not in self.deps:
                    raise GraphError(f"'{n}' depends on unknown node '{d}'")
        self.topological_order()  # raises on cycle

    def topological_order(self):
        indeg = {n: len(ds) for n, ds in self.deps.items()}
        order, queue = [], [n for n, k in indeg.items() if k == 0]
        while queue:
            n = queue.pop(0)
            order.append(n)
            for m, ds in self.deps.items():
                if n in ds:
                    indeg[m] -= 1
                    if indeg[m] == 0:
                        queue.append(m)
        if len(order) != len(self.deps):
            raise GraphError("dependency cycle detected")
        return order

    def levels(self):
        """Stage number per node (0 = no dependencies); nodes in one stage can run concurrently."""
        lv = {}
        for n in self.topological_order():
            lv[n] = 1 + max((lv[d] for d in self.deps[n]), default=-1)
        return lv

    def ready(self, done: set, skip: set):
        return [n for n, ds in self.deps.items() if n not in done and n not in skip and all(d in done for d in ds)]
