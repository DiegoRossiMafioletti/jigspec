# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 7b42bf0b982825a137646a82119c67913206c17cbd19ce1e3f6fd499fc5373e8
"""Effect Protocols, domain errors, auth actor, and in-memory Fakes for `shipments`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from generated.shipments.schema import (
    ShipmentSchema,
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


class CreateShipmentEffects(Protocol):
    """Permitted side-effects for `POST /shipments`."""

    def save_shipment(self, item: ShipmentSchema) -> ShipmentSchema: ...

    def get_shipment(self, item_id: str) -> ShipmentSchema | None: ...

    def list_shipments(self) -> list[ShipmentSchema]: ...

    def delete_shipment(self, item_id: str) -> bool: ...
    def commit(self) -> None: ...

    def rollback(self) -> None: ...
    def publish_event(self, topic: str, payload: dict[str, object]) -> None: ...


class ListShipmentsEffects(Protocol):
    """Permitted side-effects for `GET /shipments`."""

    def get_shipment(self, item_id: str) -> ShipmentSchema | None: ...

    def list_shipments(self) -> list[ShipmentSchema]: ...


class ShipmentsEffects(Protocol):
    """Combined runtime effects Protocol for module `shipments`."""

    def save_shipment(self, item: ShipmentSchema) -> ShipmentSchema: ...

    def get_shipment(self, item_id: str) -> ShipmentSchema | None: ...

    def list_shipments(self) -> list[ShipmentSchema]: ...

    def delete_shipment(self, item_id: str) -> bool: ...
    def commit(self) -> None: ...

    def rollback(self) -> None: ...
    def publish_event(self, topic: str, payload: dict[str, object]) -> None: ...


class FakeShipmentsEffects:
    """In-memory deterministic fake implementing `ShipmentsEffects` for testing."""

    def __init__(self) -> None:
        self.saved_shipments: list[ShipmentSchema] = []
        self.committed: bool = False
        self.rolled_back: bool = False
        self.published_events: list[PublishedEvent] = []

    def save_shipment(
        self,
        item: ShipmentSchema,
    ) -> ShipmentSchema:
        for idx, existing in enumerate(self.saved_shipments):
            if existing.id == item.id:
                self.saved_shipments[idx] = item
                return item
        self.saved_shipments.append(item)
        return item

    def get_shipment(
        self,
        item_id: str,
    ) -> ShipmentSchema | None:
        for existing in self.saved_shipments:
            if existing.id == item_id:
                return existing
        return None

    def list_shipments(self) -> list[ShipmentSchema]:
        return list(self.saved_shipments)

    def delete_shipment(
        self,
        item_id: str,
    ) -> bool:
        for idx, existing in enumerate(self.saved_shipments):
            if existing.id == item_id:
                del self.saved_shipments[idx]
                return True
        return False

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True

    def publish_event(self, topic: str, payload: dict[str, object]) -> None:
        self.published_events.append(PublishedEvent(topic=topic, payload=payload))
