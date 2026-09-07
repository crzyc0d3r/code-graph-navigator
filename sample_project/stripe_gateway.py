"""Stripe-flavoured implementations: production and a sandbox subclass."""
from __future__ import annotations

import itertools

from .gateway import PaymentGateway, Receipt


class StripeGateway(PaymentGateway):
    """Talks to the (pretend) Stripe API."""

    name = "stripe"

    def __init__(self) -> None:
        self._ids = itertools.count(1)
        self.refunded: set[str] = set()

    def charge(self, amount: float) -> Receipt:
        amount = self.validate_amount(amount)
        return Receipt(f"st_{next(self._ids)}", amount, self.name)

    def refund(self, transaction_id: str) -> bool:
        self.refunded.add(transaction_id)
        return True


class SandboxStripeGateway(StripeGateway):
    """Same wire format, never moves money.

    Note that this class never mentions ``PaymentGateway``: it implements the
    interface only transitively, through ``StripeGateway``.
    """

    name = "stripe-sandbox"

    def charge(self, amount: float) -> Receipt:
        receipt = super().charge(amount)
        return Receipt(f"test_{receipt.transaction_id}", receipt.amount, self.name)
