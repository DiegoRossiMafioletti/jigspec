# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 70782e6ae13164d24dc9ab5216100053f1ae3bf50e8221c4512b7af0b8294857
"""Effect Protocols, domain errors, auth actor, and in-memory Fakes for `orders`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from generated.orders.schema import (
    OrderSchema,
)


class DomainError(Exception):
    """Base HTTP-agnostic domain error raised by handlers."""

    def __init__(
        self,
        detail: str,
        *,
        code: str | None = None,
        field: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.code = code
        self.field = field


class NotFoundError(DomainError):
    """Raised when a requested resource does not exist (mapped to HTTP 404)."""


class ConflictError(DomainError):
    """Raised when an operation violates a uniqueness or state rule (mapped to HTTP 409)."""


class ForbiddenError(DomainError):
    """Raised when an actor lacks permission for a resource (mapped to HTTP 403)."""


class ValidationDomainError(DomainError):
    """Raised when a business validation rule fails (mapped to HTTP 400)."""


@dataclass(frozen=True)
class PublishedEvent:
    """Event emitted via `evt.publish` effect."""

    topic: str
    payload: dict[str, object]


class CreateOrderEffects(Protocol):
    """Permitted side-effects for `POST /orders`."""

    def save_order(self, item: OrderSchema) -> OrderSchema: ...

    def get_order(self, item_id: str) -> OrderSchema | None: ...

    def list_orders(self) -> list[OrderSchema]: ...

    def delete_order(self, item_id: str) -> bool: ...
    def commit(self) -> None: ...

    def rollback(self) -> None: ...
    def publish_event(self, topic: str, payload: dict[str, object]) -> None: ...


class ListOrdersEffects(Protocol):
    """Permitted side-effects for `GET /orders`."""

    def get_order(self, item_id: str) -> OrderSchema | None: ...

    def list_orders(self) -> list[OrderSchema]: ...


class OrdersEffects(Protocol):
    """Combined runtime effects Protocol for module `orders`."""

    def save_order(self, item: OrderSchema) -> OrderSchema: ...

    def get_order(self, item_id: str) -> OrderSchema | None: ...

    def list_orders(self) -> list[OrderSchema]: ...

    def delete_order(self, item_id: str) -> bool: ...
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

    def save_order(
        self,
        item: OrderSchema,
    ) -> OrderSchema:
        for idx, existing in enumerate(self.saved_orders):
            if existing.id == item.id:
                self.saved_orders[idx] = item
                return item
        self.saved_orders.append(item)
        return item

    def get_order(
        self,
        item_id: str,
    ) -> OrderSchema | None:
        for existing in self.saved_orders:
            if existing.id == item_id:
                return existing
        return None

    def list_orders(self) -> list[OrderSchema]:
        return list(self.saved_orders)

    def delete_order(
        self,
        item_id: str,
    ) -> bool:
        for idx, existing in enumerate(self.saved_orders):
            if existing.id == item_id:
                del self.saved_orders[idx]
                return True
        return False

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True

    def publish_event(self, topic: str, payload: dict[str, object]) -> None:
        self.published_events.append(PublishedEvent(topic=topic, payload=payload))
