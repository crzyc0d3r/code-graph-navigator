"""Navigation queries against ``sample_project``."""
from __future__ import annotations

from codegraph import Graph
from codegraph.queries import (
    find_callers,
    find_definitions,
    find_implementations,
    find_overrides,
    find_references,
    group_by_identity,
    impact,
)


def test_implementations_include_alias_and_transitive_subclasses(graph: Graph) -> None:
    impls = find_implementations(graph, "PaymentGateway")
    by_name = {i.node.name: i for i in impls}
    assert set(by_name) == {"StripeGateway", "PaypalGateway", "SandboxStripeGateway"}
    assert by_name["PaypalGateway"].via.name == "Base"  # imported under an alias
    assert by_name["SandboxStripeGateway"].depth == 2  # never mentions PaymentGateway


def test_overrides_of_charge(graph: Graph) -> None:
    overrides = find_overrides(graph, "charge")
    pairs = {(o.method.parent.rsplit(".", 1)[-1], o.overridden.parent.rsplit(".", 1)[-1]) for o in overrides}
    assert pairs == {
        ("StripeGateway", "PaymentGateway"),
        ("PaypalGateway", "PaymentGateway"),
        ("SandboxStripeGateway", "StripeGateway"),
    }


def test_callers_and_impact_follow_dispatch(graph: Graph) -> None:
    callers = find_callers(graph, "sample_project.gateway.PaymentGateway.charge")
    assert [c.source for c in callers] == ["sample_project.orders.process"]

    impacted = {i.node.qualname: i.depth for i in impact(graph, "sample_project.stripe_gateway.StripeGateway.charge")}
    assert impacted["sample_project.orders.process"] == 1
    assert impacted["sample_project.app.checkout"] == 2
    assert impacted["sample_project.app.main"] == 3

    without_dispatch = impact(graph, "sample_project.paypal_gateway.PaypalGateway.charge", follow_dispatch=False)
    assert without_dispatch == []  # nobody calls the PayPal method by its concrete type


def test_same_name_different_identity(graph: Graph) -> None:
    assert {d.qualname for d in find_definitions(graph, "process")} == {
        "sample_project.orders.process",
        "sample_project.events.process",
    }
    grouped = group_by_identity(find_references(graph, "total"))
    assert len(grouped) == 4  # one field + three unrelated locals
    field_refs = grouped["sample_project.orders.Order.total"]
    assert {(e.file, e.line) for e in field_refs} >= {("orders.py", 33), ("orders.py", 49)}
    assert all(e.resolved for edges in grouped.values() for e in edges)


def test_callback_is_referenced_but_never_called(graph: Graph) -> None:
    assert find_callers(graph, "sample_project.app.send_receipt") == []
    refs = find_references(graph, "send_receipt")
    assert [(r.kind, r.source) for r in refs] == [("references", "sample_project.app.main")]
