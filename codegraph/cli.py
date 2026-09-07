"""Command-line interface: ``build``, ``query`` and ``compare``."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from .builder import build_graph
from .compare import compare, render, short_name
from .model import Edge, Graph, Node
from .queries import (
    find_callers,
    find_definitions,
    find_implementations,
    find_overrides,
    find_references,
    group_by_identity,
    impact,
)


def load_graph(path: Path, graph_file: Path | None) -> Graph:
    """Load a saved graph if given, otherwise build one from ``path``."""
    if graph_file is not None:
        return Graph.from_dict(json.loads(graph_file.read_text(encoding="utf-8")))
    return build_graph(path)


def _print_edges(edges: list[Edge], graph: Graph, indent: str = "  ") -> None:
    for edge in edges:
        print(f"{indent}{edge.location:<26} {edge.kind:<10} {edge.name:<30} in {short_name(graph, edge.source)}")


def _print_node(node: Node) -> None:
    print(f"  {node.kind:<9} {node.qualname:<55} {node.location}")


def cmd_build(args: argparse.Namespace) -> int:
    """Parse a tree, print a summary and optionally save the graph as JSON."""
    graph = build_graph(args.path)
    for key, value in graph.summary().items():
        print(f"{key:<20} {value:>6}")
    if args.dump:
        print()
        for node in sorted(graph.nodes.values(), key=lambda n: (n.file, n.line)):
            if node.kind != "variable" or args.variables:
                _print_node(node)
    if args.out is not None:
        args.out.write_text(json.dumps(graph.to_dict(), indent=1), encoding="utf-8")
        print(f"\nwrote {args.out} ({len(graph.nodes)} nodes, {len(graph.edges)} edges)")
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    """Answer one navigation question."""
    graph = load_graph(args.path, args.graph)
    if args.defs:
        nodes = find_definitions(graph, args.defs)
        print(f"definitions of '{args.defs}' ({len(nodes)}):")
        for node in nodes:
            _print_node(node)
    elif args.refs:
        refs = find_references(graph, args.refs)
        print(f"references to '{args.refs}' ({len(refs)}), grouped by identity:")
        for identity, edges in group_by_identity(refs).items():
            print(f"  {identity}")
            _print_edges(edges, graph, indent="      ")
    elif args.impls:
        impls = find_implementations(graph, args.impls)
        print(f"implementations of '{args.impls}' ({len(impls)}):")
        for impl in impls:
            alias = "" if impl.via.name.endswith(impl.via.target.rsplit(".", 1)[-1]) else f"  (inherits as '{impl.via.name}')"
            print(f"  depth {impl.depth}  {impl.node.qualname:<50} {impl.node.location}{alias}")
    elif args.callers:
        callers = find_callers(graph, args.callers)
        print(f"callers of '{args.callers}' ({len(callers)}):")
        _print_edges(callers, graph)
        if not callers:
            refs = [e for e in find_references(graph, args.callers) if e.kind == "references"]
            if refs:
                print(f"  no direct calls, but {len(refs)} reference(s) pass it around (callback?):")
                _print_edges(refs, graph)
    elif args.overrides:
        overrides = find_overrides(graph, args.overrides)
        print(f"overrides of '{args.overrides}' ({len(overrides)}):")
        for override in overrides:
            print(
                f"  {override.method.qualname:<50} {override.method.location:<24}"
                f" overrides {short_name(graph, override.overridden.qualname)}"
            )
    elif args.impact:
        hits = impact(graph, args.impact, follow_dispatch=not args.no_dispatch)
        print(f"impact of changing '{args.impact}' ({len(hits)} transitive callers):")
        for hit in hits:
            print(f"  depth {hit.depth}  {hit.node.qualname:<50} {hit.node.location:<24} via {hit.via.name} at line {hit.via.line}")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    """Print the text-search vs graph comparison table."""
    graph = load_graph(args.path, args.graph)
    print(render(compare(Path(args.path), graph, args.name, context=args.context), graph))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Assemble the argparse tree."""
    parser = argparse.ArgumentParser(prog="codegraph", description="Semantic code graph navigation for Python trees.")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="parse a tree and summarise/save its graph")
    build.add_argument("path", type=Path)
    build.add_argument("--out", type=Path, default=None, help="write the graph as JSON to this file")
    build.add_argument("--dump", action="store_true", help="list every node")
    build.add_argument("--variables", action="store_true", help="include variables in --dump")
    build.set_defaults(func=cmd_build)

    query = sub.add_parser("query", help="ask one navigation question")
    query.add_argument("path", type=Path)
    query.add_argument("--graph", type=Path, default=None, help="load a JSON graph instead of parsing")
    which = query.add_mutually_exclusive_group(required=True)
    which.add_argument("--defs", metavar="NAME", help="definitions of a name")
    which.add_argument("--refs", metavar="NAME", help="every use of a name, grouped by identity")
    which.add_argument("--impls", metavar="BASE", help="classes inheriting from BASE (transitive)")
    which.add_argument("--callers", metavar="QUALNAME", help="direct call sites of a function/method")
    which.add_argument("--overrides", metavar="METHOD", help="methods redefining METHOD of a base class")
    which.add_argument("--impact", metavar="QUALNAME", help="transitive callers of a function/method")
    query.add_argument("--no-dispatch", action="store_true", help="for --impact: ignore override chains")
    query.set_defaults(func=cmd_query)

    cmp = sub.add_parser("compare", help="text search vs graph for one name")
    cmp.add_argument("path", type=Path)
    cmp.add_argument("--name", required=True, help="identifier to look for")
    cmp.add_argument("--graph", type=Path, default=None, help="load a JSON graph instead of parsing")
    cmp.add_argument("--context", type=int, default=40, help="lines an agent reads around each text hit")
    cmp.set_defaults(func=cmd_compare)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point used by ``python -m codegraph``."""
    args = build_parser().parse_args(argv)
    return int(args.func(args))
