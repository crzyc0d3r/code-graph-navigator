"""Side-by-side comparison of text search and graph navigation for one name."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .model import Edge, Graph, Node
from .queries import (
    Implementation,
    Override,
    find_definitions,
    find_implementations,
    find_overrides,
    find_references,
    group_by_identity,
)
from .textsearch import Hit, Location, ReadingCost, reading_cost, search_cost, text_search


@dataclass(frozen=True)
class GraphAnswer:
    """Everything the graph knows about a name."""

    definitions: list[Node]
    references: list[Edge]
    implementations: list[Implementation]
    overrides: list[Override]

    @property
    def facts(self) -> int:
        """Number of individual facts (definitions, uses, subclasses, overrides)."""
        return len(self.definitions) + len(self.references) + len(self.implementations) + len(self.overrides)

    def locations(self, edge_context: int = 2) -> list[Location]:
        """Source ranges an agent must read to consume this answer: whole
        definitions, plus a few lines around each use."""
        spans = [Location(n.file, n.line, n.end_line) for n in self.definitions]
        spans += [Location(i.node.file, i.node.line, i.node.end_line) for i in self.implementations]
        spans += [Location(o.method.file, o.method.line, o.method.end_line) for o in self.overrides]
        spans += [Location(e.file, max(1, e.line - edge_context), e.line + edge_context) for e in self.references]
        return spans

    def fact_lines(self) -> set[tuple[str, int]]:
        """Lines carrying a use, subclass or override fact (definitions excluded)."""
        lines = {(e.file, e.line) for e in self.references}
        lines |= {(i.node.file, i.node.line) for i in self.implementations}
        lines |= {(o.method.file, o.method.line) for o in self.overrides}
        return lines


@dataclass(frozen=True)
class Comparison:
    """Result of :func:`compare`."""

    name: str
    hits: list[Hit]
    text_cost: ReadingCost
    answer: GraphAnswer
    graph_cost: ReadingCost

    @property
    def invisible_facts(self) -> int:
        """Graph facts on lines that do not contain the searched word at all."""
        hit_lines = {(h.file, h.line) for h in self.hits}
        return len(self.answer.fact_lines() - hit_lines)


def graph_answer(graph: Graph, name: str) -> GraphAnswer:
    """Collect definitions, references, implementations and overrides."""
    definitions = find_definitions(graph, name)
    implementations = find_implementations(graph, name) if any(d.kind == "class" for d in definitions) else []
    overrides = find_overrides(graph, name) if any(d.kind == "method" for d in definitions) else []
    return GraphAnswer(definitions, find_references(graph, name), implementations, overrides)


def compare(root: Path, graph: Graph, name: str, context: int = 40, edge_context: int = 2) -> Comparison:
    """Run both approaches for ``name`` and estimate their reading cost."""
    hits = text_search(root, name)
    answer = graph_answer(graph, name)
    return Comparison(
        name=name,
        hits=hits,
        text_cost=search_cost(root, hits, context),
        answer=answer,
        graph_cost=reading_cost(root, answer.locations(edge_context)),
    )


def short_name(graph: Graph, qualname: str) -> str:
    """Qualified name without its module prefix (``Order.add``)."""
    current = qualname
    while current in graph.nodes and graph.nodes[current].kind != "module":
        current = graph.nodes[current].parent or ""
    if current and qualname.startswith(current + "."):
        return qualname[len(current) + 1 :]
    return qualname


def format_table(rows: list[list[str]]) -> str:
    """Left-align the first column, right-align the rest."""
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = []
    for row in rows:
        cells = [row[0].ljust(widths[0])] + [cell.rjust(widths[i]) for i, cell in enumerate(row) if i > 0]
        lines.append("  ".join(cells).rstrip())
    return "\n".join(lines)


def render(comparison: Comparison, graph: Graph) -> str:
    """Human-readable comparison table followed by the graph's facts."""
    answer = comparison.answer
    text_cost, graph_cost = comparison.text_cost, comparison.graph_cost
    rows = [
        [f'"{comparison.name}"', "text search", "code graph"],
        ["matched lines / graph facts", str(len(comparison.hits)), str(answer.facts)],
        ["distinct identities", "1 (assumed)", str(len(answer.definitions))],
        ["facts on lines without the word", "0 (by construction)", str(comparison.invisible_facts)],
        ["files to open", str(text_cost.files), str(graph_cost.files)],
        ["lines to read", f"{text_cost.lines:,}", f"{graph_cost.lines:,}"],
        ["estimated tokens to read", f"{text_cost.tokens:,}", f"{graph_cost.tokens:,}"],
    ]
    out = [format_table(rows), "", "graph facts:"]
    grouped = group_by_identity(answer.references)
    for definition in answer.definitions:
        out.append(f"  {definition.kind} {definition.qualname}  ({definition.location})")
        for edge in grouped.pop(definition.qualname, []):
            out.append(f"      {edge.location:<24} {edge.kind:<10} {edge.name:<28} in {short_name(graph, edge.source)}")
    for identity, edges in grouped.items():
        out.append(f"  unresolved {identity}")
        for edge in edges:
            out.append(f"      {edge.location:<24} {edge.kind:<10} {edge.name:<28} in {short_name(graph, edge.source)}")
    for impl in answer.implementations:
        alias = "" if impl.via.name == impl.via.target.rsplit(".", 1)[-1] else f", inherits as '{impl.via.name}'"
        out.append(f"  implementation {impl.node.qualname}  ({impl.node.location}, depth {impl.depth}{alias})")
    for override in answer.overrides:
        out.append(
            f"  override {override.method.qualname}  ({override.method.location}) "
            f"overrides {short_name(graph, override.overridden.qualname)}"
        )
    return "\n".join(out)
