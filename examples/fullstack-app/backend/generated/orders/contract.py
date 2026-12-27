# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 3d9145bdd6a7d69ae6170e920f891450b35cd23377db7576cefbfce1f3dd347c
"""Effect Protocols and in-memory Fakes for module `orders`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from generated.orders.schema import (
    OrderSchema,
)


@dataclass(frozen=True)
class PublishedEvent:
    """Event emitted via `evt.publish` effect."""

    topic: str
    payload: dict[str, object]


class CreateOrderEffects(Protocol):
    """Permitted side-effects for `POST /orders`."""

    def save_order(self, item: OrderSchema) -> OrderSchema: ...

    def list_orders(self) -> list[OrderSchema]: ...
    def commit(self) -> None: ...

    def rollback(self) -> None: ...
    def publish_event(self, topic: str, payload: dict[str, object]) -> None: ...


class ListOrdersEffects(Protocol):
    """Permitted side-effects for `GET /orders`."""

    def list_orders(self) -> list[OrderSchema]: ...


class OrdersEffects(Protocol):
    """Combined runtime effects Protocol for module `orders`."""

    def save_order(self, item: OrderSchema) -> OrderSchema: ...

    def list_orders(self) -> list[OrderSchema]: ...
    def commit(self) -> None: ...

    def rollback(self) -> None: ...
    def publish_event(self, topic: str, payload: dict[str, object]) -> None: ...


class FakeOrdersEffects:
    """In-memory deterministic fake implementing `OrdersEffects` for testing."""

    def __init__(self) -> None:
        self.saved_orders: list[OrderSchema] = []
        self.committed: bool = False
        self.rolled_back: bool = False
        self.published_events: list[PublishedEvent] = []

    def save_order(self, item: OrderSchema) -> OrderSchema:
        self.saved_orders.append(item)
        return item

    def list_orders(self) -> list[OrderSchema]:
        return list(self.saved_orders)

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True

    def publish_event(self, topic: str, payload: dict[str, object]) -> None:
        self.published_events.append(PublishedEvent(topic=topic, payload=payload))
