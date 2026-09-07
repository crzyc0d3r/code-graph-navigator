"""Graph data model: nodes, edges and a dict-based adjacency container.

Every node and edge carries the file path and line number it was extracted
from, so query results can be turned straight into "open this file at this
line" instructions for a human or a coding agent.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any

NODE_KINDS = ("module", "class", "function", "method", "attribute", "variable")
EDGE_KINDS = ("defines", "calls", "inherits", "references")


@dataclass(frozen=True)
class Node:
    """A named program entity (module, class, function, attribute, ...)."""

    qualname: str
    kind: str
    name: str
    file: str
    line: int
    end_line: int
    parent: str | None = None

    @property
    def is_callable(self) -> bool:
        """True for functions and methods."""
        return self.kind in ("function", "method")

    @property
    def location(self) -> str:
        """``file:line`` string for printing."""
        return f"{self.file}:{self.line}"


@dataclass(frozen=True)
class Edge:
    """A directed relation between two entities.

    ``target`` is a qualified name. When ``resolved`` is False the target could
    not be tied to a node in the graph; it is then either an external dotted
    name (``itertools.count``) or ``?<text as written>``.
    """

    kind: str
    source: str
    target: str
    name: str
    file: str
    line: int
    resolved: bool = True

    @property
    def location(self) -> str:
        """``file:line`` string for printing."""
        return f"{self.file}:{self.line}"


class Graph:
    """Nodes keyed by qualified name plus incoming/outgoing adjacency lists."""

    def __init__(self) -> None:
        self.nodes: dict[str, Node] = {}
        self.edges: list[Edge] = []
        self._out: dict[str, list[Edge]] = defaultdict(list)
        self._in: dict[str, list[Edge]] = defaultdict(list)
        self._by_name: dict[str, list[str]] = defaultdict(list)

    # -- mutation -----------------------------------------------------------
    def add_node(self, node: Node) -> Node:
        """Insert ``node`` unless a node with the same qualified name exists."""
        existing = self.nodes.get(node.qualname)
        if existing is not None:
            return existing
        self.nodes[node.qualname] = node
        self._by_name[node.name].append(node.qualname)
        return node

    def add_edge(self, edge: Edge) -> None:
        """Insert an edge and index it by source and target."""
        self.edges.append(edge)
        self._out[edge.source].append(edge)
        self._in[edge.target].append(edge)

    # -- lookups ------------------------------------------------------------
    def outgoing(self, qualname: str, kind: str | None = None) -> list[Edge]:
        """Edges leaving ``qualname``, optionally filtered by kind."""
        return [e for e in self._out.get(qualname, []) if kind is None or e.kind == kind]

    def incoming(self, qualname: str, kind: str | None = None) -> list[Edge]:
        """Edges arriving at ``qualname``, optionally filtered by kind."""
        return [e for e in self._in.get(qualname, []) if kind is None or e.kind == kind]

    def by_name(self, name: str) -> list[Node]:
        """All nodes whose simple (unqualified) name is ``name``."""
        return [self.nodes[q] for q in self._by_name.get(name, [])]

    def children(self, qualname: str) -> list[Node]:
        """Nodes directly defined inside ``qualname``."""
        return [
            self.nodes[e.target]
            for e in self.outgoing(qualname, "defines")
            if e.target in self.nodes
        ]

    def bases(self, class_qualname: str) -> list[str]:
        """Resolved direct base classes of a class."""
        return [e.target for e in self.outgoing(class_qualname, "inherits") if e.resolved]

    def ancestors(self, class_qualname: str) -> list[str]:
        """All resolved base classes, nearest first (breadth-first)."""
        seen: list[str] = []
        queue = list(self.bases(class_qualname))
        while queue:
            current = queue.pop(0)
            if current in seen:
                continue
            seen.append(current)
            queue.extend(self.bases(current))
        return seen

    def member(self, owner: str, name: str) -> Node | None:
        """Look up ``name`` defined in ``owner``; for classes, search bases too."""
        for child in self.children(owner):
            if child.name == name:
                return child
        owner_node = self.nodes.get(owner)
        if owner_node is not None and owner_node.kind == "class":
            for base in self.ancestors(owner):
                for child in self.children(base):
                    if child.name == name:
                        return child
        return None

    def summary(self) -> dict[str, int]:
        """Counts per node kind and edge kind."""
        counts: dict[str, int] = {f"nodes.{k}": 0 for k in NODE_KINDS}
        counts.update({f"edges.{k}": 0 for k in EDGE_KINDS})
        for node in self.nodes.values():
            counts[f"nodes.{node.kind}"] += 1
        for edge in self.edges:
            counts[f"edges.{edge.kind}"] += 1
        counts["edges.unresolved"] = sum(1 for e in self.edges if not e.resolved)
        return counts

    # -- serialisation ------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        """Plain-dict form suitable for ``json.dump``."""
        return {
            "nodes": [asdict(n) for n in self.nodes.values()],
            "edges": [asdict(e) for e in self.edges],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Graph":
        """Inverse of :meth:`to_dict`."""
        graph = cls()
        for raw in data["nodes"]:
            graph.add_node(Node(**raw))
        for raw in data["edges"]:
            graph.add_edge(Edge(**raw))
        return graph
