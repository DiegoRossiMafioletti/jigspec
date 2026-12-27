# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: d935ffa536a1eb9fe0173fc83c8fe7532b801cb3aa2716ab98ae0b45f4a03f19
"""Effect Protocols and in-memory Fakes for module `shipments`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from generated.shipments.schema import (
    ShipmentSchema,
)


@dataclass(frozen=True)
class PublishedEvent:
    """Event emitted via `evt.publish` effect."""

    topic: str
    payload: dict[str, object]


class CreateShipmentEffects(Protocol):
    """Permitted side-effects for `POST /shipments`."""

    def save_shipment(self, item: ShipmentSchema) -> ShipmentSchema: ...

    def list_shipments(self) -> list[ShipmentSchema]: ...
    def commit(self) -> None: ...

    def rollback(self) -> None: ...
    def publish_event(self, topic: str, payload: dict[str, object]) -> None: ...


class ListShipmentsEffects(Protocol):
    """Permitted side-effects for `GET /shipments`."""

    def list_shipments(self) -> list[ShipmentSchema]: ...


class ShipmentsEffects(Protocol):
    """Combined runtime effects Protocol for module `shipments`."""

    def save_shipment(self, item: ShipmentSchema) -> ShipmentSchema: ...

    def list_shipments(self) -> list[ShipmentSchema]: ...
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

    def save_shipment(self, item: ShipmentSchema) -> ShipmentSchema:
        self.saved_shipments.append(item)
        return item

    def list_shipments(self) -> list[ShipmentSchema]:
        return list(self.saved_shipments)

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True

    def publish_event(self, topic: str, payload: dict[str, object]) -> None:
        self.published_events.append(PublishedEvent(topic=topic, payload=payload))
