"""Structure of the graph built from ``sample_project``."""
from __future__ import annotations

import json

from codegraph import Graph
from codegraph.builder import module_name
from tests.conftest import SAMPLE


def test_modules_and_kinds(graph: Graph) -> None:
    modules = {n.qualname for n in graph.nodes.values() if n.kind == "module"}
    assert modules == {
        "sample_project",
        "sample_project.app",
        "sample_project.events",
        "sample_project.gateway",
        "sample_project.orders",
        "sample_project.paypal_gateway",
        "sample_project.stripe_gateway",
    }
    assert graph.nodes["sample_project.orders.Order"].kind == "class"
    assert graph.nodes["sample_project.orders.Order.total"].kind == "attribute"
    assert graph.nodes["sample_project.stripe_gateway.StripeGateway.charge"].kind == "method"
    assert graph.nodes["sample_project.orders.process"].kind == "function"
    assert graph.nodes["sample_project.orders.apply_discount.<locals>.total"].kind == "variable"


def test_every_node_and_edge_has_a_location(graph: Graph) -> None:
    for node in graph.nodes.values():
        assert node.file.endswith(".py") and node.line >= 1 and node.end_line >= node.line
    for edge in graph.edges:
        assert edge.file.endswith(".py") and edge.line >= 1


def test_inherits_edges_resolve_aliases_and_transitive_bases(graph: Graph) -> None:
    assert graph.bases("sample_project.stripe_gateway.StripeGateway") == ["sample_project.gateway.PaymentGateway"]
    assert graph.bases("sample_project.paypal_gateway.PaypalGateway") == ["sample_project.gateway.PaymentGateway"]
    assert graph.ancestors("sample_project.stripe_gateway.SandboxStripeGateway") == [
        "sample_project.stripe_gateway.StripeGateway",
        "sample_project.gateway.PaymentGateway",
    ]


def test_calls_resolve_through_annotations_super_and_return_types(graph: Graph) -> None:
    targets = {(e.source, e.target) for e in graph.edges if e.kind == "calls" and e.resolved}
    # ``gateway: PaymentGateway`` parameter -> interface method
    assert ("sample_project.orders.process", "sample_project.gateway.PaymentGateway.charge") in targets
    # ``super().charge`` -> nearest base implementation
    assert (
        "sample_project.stripe_gateway.SandboxStripeGateway.charge",
        "sample_project.stripe_gateway.StripeGateway.charge",
    ) in targets
    # ``bus = EventBus()`` constructor call gives ``bus`` its type
    assert ("sample_project.app.main", "sample_project.events.EventBus.subscribe") in targets
    # ``receipt = orders.process(...)`` uses the return annotation of process
    refs = {(e.source, e.target) for e in graph.edges if e.kind == "references" and e.resolved}
    assert ("sample_project.app.checkout", "sample_project.gateway.Receipt.amount") in refs


def test_module_name_convention() -> None:
    assert module_name(SAMPLE, SAMPLE / "orders.py") == "sample_project.orders"
    assert module_name(SAMPLE, SAMPLE / "__init__.py") == "sample_project"
    assert module_name(SAMPLE.parent, SAMPLE / "app.py") == "sample_project.app"


def test_json_round_trip(graph: Graph) -> None:
    clone = Graph.from_dict(json.loads(json.dumps(graph.to_dict())))
    assert clone.nodes == graph.nodes
    assert clone.edges == graph.edges
    assert clone.summary() == graph.summary()
