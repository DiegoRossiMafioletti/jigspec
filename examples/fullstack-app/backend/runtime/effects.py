"""Concrete runtime effects backed by SQLAlchemy 2.0 and an in-memory event bus."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Literal, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from generated.orders.contract import OrdersEffects, PublishedEvent
from generated.orders.model import OrderModel
from generated.orders.schema import OrderSchema, OrderStatus
from runtime.db import SessionLocal

logger = logging.getLogger("jigspec.example.effects")

_VALID_STATUSES: set[str] = {"pending", "paid", "cancelled"}


class InMemoryEventBus:
    """Minimal event bus recording published domain events."""

    def __init__(self) -> None:
        self.events: list[PublishedEvent] = []

    def publish(self, topic: str, payload: dict[str, object]) -> None:
        self.events.append(PublishedEvent(topic=topic, payload=payload))
        # Log topic metadata only — avoid logging raw payload fields that could carry PII.
        logger.info("Published domain event topic=%s", topic)


event_bus = InMemoryEventBus()


def _to_order_status(raw: str) -> OrderStatus:
    if raw not in _VALID_STATUSES:
        raise ValueError(f"Unexpected persisted order status: {raw!r}")
    return cast(Literal["pending", "paid", "cancelled"], raw)


class SqlAlchemyOrdersEffects:
    """Concrete implementation of `OrdersEffects` using parameterized ORM operations."""

    def __init__(self, session: Session, bus: InMemoryEventBus) -> None:
        self._session = session
        self._bus = bus

    def save_order(self, item: OrderSchema) -> OrderSchema:
        record = OrderModel(
            id=item.id,
            customer_id=item.customer_id,
            total=item.total,
            status=item.status,
        )
        self._session.add(record)
        self._session.flush()
        return OrderSchema(
            id=record.id,
            customer_id=record.customer_id,
            total=record.total,
            status=_to_order_status(record.status),
        )

    def get_order(self, item_id: str) -> OrderSchema | None:
        row = self._session.get(OrderModel, item_id)
        if row is None:
            return None
        return OrderSchema(
            id=row.id,
            customer_id=row.customer_id,
            total=row.total,
            status=_to_order_status(row.status),
        )

    def list_orders(self) -> list[OrderSchema]:
        rows = self._session.scalars(select(OrderModel)).all()
        return [
            OrderSchema(
                id=row.id,
                customer_id=row.customer_id,
                total=row.total,
                status=_to_order_status(row.status),
            )
            for row in rows
        ]

    def delete_order(self, item_id: str) -> bool:
        row = self._session.get(OrderModel, item_id)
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


def get_orders_effects() -> Iterator[OrdersEffects]:
    """FastAPI dependency yielding a transactional `OrdersEffects` instance."""
    session = SessionLocal()
    try:
        yield SqlAlchemyOrdersEffects(session=session, bus=event_bus)
    finally:
        session.close()
