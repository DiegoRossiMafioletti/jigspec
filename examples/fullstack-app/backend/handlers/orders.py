# jigspec-spec-sha256: 3d9145bdd6a7d69ae6170e920f891450b35cd23377db7576cefbfce1f3dd347c
"""Business logic handlers for the orders module (LLM sandbox)."""

from __future__ import annotations

from uuid import uuid4

from generated.orders.contract import CreateOrderEffects, ListOrdersEffects
from generated.orders.schema import CreateOrderInput, OrderSchema


def handle_create_order(
    payload: CreateOrderInput,
    effects: CreateOrderEffects,
) -> OrderSchema:
    """Create a pending order, persist it inside the transaction, and publish an event."""
    order = OrderSchema(
        id=str(uuid4()),
        customer_id=payload.customer_id,
        total=payload.total,
        status="pending",
    )
    saved = effects.save_order(order)
    effects.publish_event(
        "order.created",
        {
            "order_id": saved.id,
            "customer_id": saved.customer_id,
            "total": saved.total,
            "status": saved.status,
        },
    )
    return saved


def handle_list_orders(effects: ListOrdersEffects) -> list[OrderSchema]:
    """Return all persisted orders using read-only effects."""
    return effects.list_orders()
