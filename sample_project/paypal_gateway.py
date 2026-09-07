"""PayPal implementation.

The interface is imported under an alias, so the class definition below shares
no words with the query "who implements PaymentGateway?".
"""
from __future__ import annotations

from .gateway import PaymentGateway as Base
from .gateway import Receipt


class PaypalGateway(Base):
    """Keeps an in-memory ledger instead of talking to a network."""

    name = "paypal"

    def __init__(self) -> None:
        self.ledger: list[Receipt] = []

    def charge(self, amount: float) -> Receipt:
        amount = self.validate_amount(amount)
        receipt = Receipt(f"pp_{len(self.ledger) + 1}", amount, self.name)
        self.ledger.append(receipt)
        return receipt

    def refund(self, transaction_id: str) -> bool:
        return any(entry.transaction_id == transaction_id for entry in self.ledger)
