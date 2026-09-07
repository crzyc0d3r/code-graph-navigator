"""Navigation queries over a :class:`~codegraph.model.Graph`.

Every function accepts either a simple name (``charge``), a qualified-name
suffix (``Order.total``) or a full qualified name
(``sample_project.orders.Order.total``).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .model import Edge, Graph, Node


@dataclass(frozen=True)
class Implementation:
    """A class that (transitively) inherits from the queried base."""

    node: Node
    depth: int
    via: Edge  # the ``inherits`` edge that connected it


@dataclass(frozen=True)
class Override:
    """A method that redefines a method of an ancestor class."""

    method: Node
    overridden: Node


@dataclass(frozen=True)
class Impacted:
    """A function reachable by walking callers backwards."""

    node: Node
    depth: int
    via: Edge  # the ``calls`` edge that connected it


def _by_location(edge: Edge) -> tuple[str, int]:
    return edge.file, edge.line


def last_component(text: str) -> str:
    """``a.b.c`` -> ``c``; ``foo()`` -> ``foo``."""
    return text.rsplit(".", 1)[-1].split("(")[0]


def find_definitions(graph: Graph, name: str) -> list[Node]:
    """Nodes whose qualified name is ``name``, ends with ``.name`` or whose
    simple name is ``name``."""
    if name in graph.nodes:
        return [graph.nodes[name]]
    if "." in name:
        suffix = "." + name
        return [n for q, n in graph.nodes.items() if q.endswith(suffix)]
    return list(graph.by_name(name))


def find_references(graph: Graph, name: str) -> list[Edge]:
    """Every use of ``name``: reads, writes, calls, base-class positions
    and imports. Resolved edges are matched by identity, unresolved edges by
    the text as written."""
    wanted = {n.qualname for n in find_definitions(graph, name)}
    simple = last_component(name)
    hits = [
        e
        for e in graph.edges
        if e.kind != "defines"
        and ((e.resolved and e.target in wanted) or (not e.resolved and last_component(e.name) == simple))
    ]
    return sorted(hits, key=_by_location)


def identity_of(edge: Edge) -> str:
    """Group key for references: the resolved target or ``?text``."""
    return edge.target if edge.resolved else f"?{last_component(edge.name)}"


def group_by_identity(edges: list[Edge]) -> dict[str, list[Edge]]:
    """Bucket edges by the entity they point at, most-referenced first."""
    groups: dict[str, list[Edge]] = defaultdict(list)
    for edge in edges:
        groups[identity_of(edge)].append(edge)
    return dict(sorted(groups.items(), key=lambda item: (-len(item[1]), item[0])))


def find_callers(graph: Graph, qualified_name: str) -> list[Edge]:
    """Direct call sites of a function, method or class (constructor)."""
    targets = [n for n in find_definitions(graph, qualified_name) if n.is_callable or n.kind == "class"]
    edges = [e for n in targets for e in graph.incoming(n.qualname, "calls")]
    return sorted(edges, key=_by_location)


def find_implementations(graph: Graph, base_class: str) -> list[Implementation]:
    """Classes inheriting from ``base_class``, including transitively."""
    roots = [n for n in find_definitions(graph, base_class) if n.kind == "class"]
    found: dict[str, Implementation] = {}
    frontier = [(root.qualname, 0) for root in roots]
    while frontier:
        current, depth = frontier.pop(0)
        for edge in graph.incoming(current, "inherits"):
            if not edge.resolved or edge.source in found or edge.source in {r.qualname for r in roots}:
                continue
            found[edge.source] = Implementation(graph.nodes[edge.source], depth + 1, edge)
            frontier.append((edge.source, depth + 1))
    return sorted(found.values(), key=lambda i: (i.depth, i.node.qualname))


def find_overrides(graph: Graph, method_name: str) -> list[Override]:
    """Methods named ``method_name`` that redefine an ancestor's method."""
    overrides: list[Override] = []
    for method in find_definitions(graph, method_name):
        if method.kind != "method" or method.parent is None:
            continue
        for ancestor in graph.ancestors(method.parent):
            base_method = graph.member(ancestor, method.name)
            if base_method is not None and base_method.kind == "method":
                overrides.append(Override(method, base_method))
                break
    return sorted(overrides, key=lambda o: (o.method.file, o.method.line))


def _dispatch_family(graph: Graph, method: Node) -> list[Node]:
    """The method plus every declaration it overrides or is overridden by."""
    family = [method]
    if method.kind != "method" or method.parent is None:
        return family
    for ancestor in graph.ancestors(method.parent):
        base = graph.member(ancestor, method.name)
        if base is not None and base.kind == "method" and base not in family:
            family.append(base)
    for impl in find_implementations(graph, method.parent):
        sub = graph.member(impl.node.qualname, method.name)
        if sub is not None and sub.parent == impl.node.qualname and sub not in family:
            family.append(sub)
    return family


def impact(graph: Graph, qualified_name: str, follow_dispatch: bool = True) -> list[Impacted]:
    """Transitive callers of a function/method.

    With ``follow_dispatch`` a method's override chain is treated as one
    entity, so callers that go through an abstract base class are included
    when you ask about a concrete implementation (and vice versa).
    """
    seeds = [n for n in find_definitions(graph, qualified_name) if n.is_callable or n.kind == "class"]
    if follow_dispatch:
        seeds = [m for seed in seeds for m in _dispatch_family(graph, seed)]
    seen = {s.qualname for s in seeds}
    found: dict[str, Impacted] = {}
    frontier = [(s.qualname, 0) for s in seeds]
    while frontier:
        current, depth = frontier.pop(0)
        for edge in graph.incoming(current, "calls"):
            if not edge.resolved or edge.source in seen:
                continue
            seen.add(edge.source)
            found[edge.source] = Impacted(graph.nodes[edge.source], depth + 1, edge)
            frontier.append((edge.source, depth + 1))
    return sorted(found.values(), key=lambda i: (i.depth, i.node.qualname))
