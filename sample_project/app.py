"""Wires the pieces together: pick a gateway, charge an order, notify listeners."""
from __future__ import annotations

import argparse
from typing import Sequence

from . import events, orders
from .events import Event, EventBus
from .gateway import PaymentGateway
from .orders import LineItem, Order
from .paypal_gateway import PaypalGateway
from .stripe_gateway import SandboxStripeGateway, StripeGateway

GATEWAYS: dict[str, type[PaymentGateway]] = {
    "stripe": StripeGateway,
    "paypal": PaypalGateway,
    "sandbox": SandboxStripeGateway,
}


def build_gateway(kind: str) -> PaymentGateway:
    """Factory: the caller only ever sees the interface type."""
    try:
        return GATEWAYS[kind]()
    except KeyError:
        raise SystemExit(f"unknown gateway {kind!r}; choose from {sorted(GATEWAYS)}") from None


def send_receipt(event: Event) -> None:
    """Callback registered on the bus; nothing in the code base calls it by name."""
    total = event.payload["amount"]
    print(f"receipt -> {event.payload['email']}: {total:.2f} via {event.payload['provider']}")


def checkout(order: Order, gateway: PaymentGateway, bus: EventBus) -> None:
    """Charge the order and broadcast the outcome."""
    receipt = orders.process(order, gateway)
    bus.publish(
        "order.paid",
        {"email": order.customer_email, "amount": receipt.amount, "provider": receipt.provider},
    )
    print(events.process(bus.history[-1]))


def main(argv: Sequence[str] | None = None) -> None:
    """Run one demo checkout."""
    parser = argparse.ArgumentParser(description="Toy checkout used by the code graph demo.")
    parser.add_argument("--gateway", choices=sorted(GATEWAYS), default="sandbox")
    args = parser.parse_args(argv)

    bus = EventBus()
    bus.subscribe("order.paid", send_receipt)
    order = Order("ada@example.com")
    order.add(LineItem("book", 12.5, 2))
    order.add(LineItem("pen", 1.25, 4))
    print(f"order total: {order.total:.2f} (after 10% discount: {orders.apply_discount(order, 10):.2f})")
    checkout(order, build_gateway(args.gateway), bus)


if __name__ == "__main__":
    main()
