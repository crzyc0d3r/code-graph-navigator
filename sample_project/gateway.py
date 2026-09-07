"""Payment gateway interface shared by every concrete provider."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class Receipt:
    """Outcome of a successful charge."""

    transaction_id: str
    amount: float
    provider: str


class PaymentGateway(ABC):
    """Interface every payment provider implements."""

    name: str = "abstract"

    @abstractmethod
    def charge(self, amount: float) -> Receipt:
        """Charge ``amount`` and return a receipt."""

    @abstractmethod
    def refund(self, transaction_id: str) -> bool:
        """Refund a previous charge; return True on success."""

    def describe(self) -> str:
        """Human-readable label used in logs and receipts."""
        return f"{self.name} gateway"

    def validate_amount(self, amount: float) -> float:
        """Shared guard used by the implementations before charging."""
        if amount <= 0:
            raise ValueError(f"amount must be positive, got {amount}")
        return round(amount, 2)
