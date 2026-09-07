"""Orders and the checkout step that charges them."""
from __future__ import annotations

from dataclasses import dataclass, field

from .gateway import PaymentGateway, Receipt


@dataclass
class LineItem:
    """One purchasable line of an order."""

    sku: str
    unit_price: float
    quantity: int = 1

    @property
    def subtotal(self) -> float:
        return self.unit_price * self.quantity


@dataclass
class Order:
    """A customer's basket. ``total`` is the field the shadowed locals are named after."""

    customer_email: str
    items: list[LineItem] = field(default_factory=list)
    total: float = 0.0

    def add(self, item: LineItem) -> None:
        """Append a line and keep the running total up to date."""
        self.items.append(item)
        self.total = sum(line.subtotal for line in self.items)


def apply_discount(order: Order, percent: float) -> float:
    """Return the discounted total without mutating the order.

    ``total`` below is a *local variable*: same word as ``Order.total``,
    different identity.
    """
    total = order.total * (1 - percent / 100)
    total = round(total, 2)
    return total


def process(order: Order, gateway: PaymentGateway) -> Receipt:
    """Charge an order through whichever gateway implementation is passed in."""
    return gateway.charge(order.total)
