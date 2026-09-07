"""Tiny publish/subscribe bus; callbacks are invoked by reference, never by name."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class Event:
    """Something that happened, with a free-form payload."""

    topic: str
    payload: dict[str, Any]


Handler = Callable[[Event], None]


class EventBus:
    """Fan-out of events to registered handlers."""

    def __init__(self) -> None:
        self.handlers: dict[str, list[Handler]] = {}
        self.history: list[Event] = []

    def subscribe(self, topic: str, handler: Handler) -> None:
        """Register ``handler`` for ``topic``."""
        self.handlers.setdefault(topic, []).append(handler)

    def publish(self, topic: str, payload: dict[str, Any]) -> int:
        """Deliver an event; the handler name never appears at the call site."""
        event = Event(topic, payload)
        self.history.append(event)
        listeners = self.handlers.get(topic, [])
        for handler in listeners:
            handler(event)
        return len(listeners)


def process(event: Event) -> str:
    """Render an event for the audit log. Unrelated to ``orders.process``."""
    total = len(event.payload)
    return f"{event.topic}: {total} field(s)"
