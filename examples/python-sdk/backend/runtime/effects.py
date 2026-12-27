"""Concrete SQLAlchemy 2.0 + event bus effects for python-sdk."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from decimal import Decimal
from typing import Literal, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from generated.shipments.contract import PublishedEvent, ShipmentsEffects
from generated.shipments.model import ShipmentModel
from generated.shipments.schema import ShipmentSchema, ShipmentStatus
from runtime.db import SessionLocal

logger = logging.getLogger("jigspec.example.shipments.effects")
_VALID_STATUSES: set[str] = {"created", "in_transit", "delivered"}


class InMemoryEventBus:
    """Minimal event bus recording published domain events."""

    def __init__(self) -> None:
        self.events: list[PublishedEvent] = []

    def publish(self, topic: str, payload: dict[str, object]) -> None:
        self.events.append(PublishedEvent(topic=topic, payload=payload))
        logger.info("Published domain event topic=%s", topic)


event_bus = InMemoryEventBus()


def _to_status(raw: str) -> ShipmentStatus:
    if raw not in _VALID_STATUSES:
        raise ValueError(f"Unexpected persisted shipment status: {raw!r}")
    return cast(Literal["created", "in_transit", "delivered"], raw)


class SqlAlchemyShipmentsEffects:
    """Concrete implementation of `ShipmentsEffects` using parameterized ORM queries."""

    def __init__(self, session: Session, bus: InMemoryEventBus) -> None:
        self._session = session
        self._bus = bus

    def save_shipment(self, item: ShipmentSchema) -> ShipmentSchema:
        record = ShipmentModel(
            id=item.id,
            tracking_ref=item.tracking_ref,
            weight_kg=item.weight_kg,
            status=item.status,
        )
        self._session.add(record)
        self._session.flush()
        return ShipmentSchema(
            id=record.id,
            tracking_ref=record.tracking_ref,
            weight_kg=Decimal(record.weight_kg),
            status=_to_status(record.status),
        )

    def get_shipment(self, item_id: str) -> ShipmentSchema | None:
        row = self._session.get(ShipmentModel, item_id)
        if row is None:
            return None
        return ShipmentSchema(
            id=row.id,
            tracking_ref=row.tracking_ref,
            weight_kg=Decimal(row.weight_kg),
            status=_to_status(row.status),
        )

    def list_shipments(self) -> list[ShipmentSchema]:
        rows = self._session.scalars(select(ShipmentModel)).all()
        return [
            ShipmentSchema(
                id=row.id,
                tracking_ref=row.tracking_ref,
                weight_kg=Decimal(row.weight_kg),
                status=_to_status(row.status),
            )
            for row in rows
        ]

    def delete_shipment(self, item_id: str) -> bool:
        row = self._session.get(ShipmentModel, item_id)
        if row is None:
            return False
        self._session.delete(row)
        self._session.flush()
        return True

    def publish_event(self, topic: str, payload: dict[str, object]) -> None:
        self._bus.publish(topic, payload)

    def commit(self) -> None:
        self._session.commit()

    def rollback(self) -> None:
        self._session.rollback()


def get_shipments_effects() -> Iterator[ShipmentsEffects]:
    """FastAPI dependency yielding transactional `ShipmentsEffects`."""
    session = SessionLocal()
    try:
        yield SqlAlchemyShipmentsEffects(session=session, bus=event_bus)
    finally:
        session.close()
