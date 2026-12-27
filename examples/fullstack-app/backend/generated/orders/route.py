# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 3d9145bdd6a7d69ae6170e920f891450b35cd23377db7576cefbfce1f3dd347c
"""FastAPI router with automatic transaction lifecycle for module `orders`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from generated.orders.contract import OrdersEffects
from generated.orders.schema import (
    CreateOrderInput,
    OrderSchema,
)
from handlers.orders import (
    handle_create_order,
    handle_list_orders,
)
from runtime.effects import get_orders_effects

router = APIRouter(tags=["orders"])


@router.post(
    "/orders",
    response_model=OrderSchema,
    status_code=201,
    summary="Create a new order",
)
def create_order_endpoint(
    payload: CreateOrderInput,
    effects: Annotated[OrdersEffects, Depends(get_orders_effects)],
) -> OrderSchema:
    try:
        result = handle_create_order(payload, effects)
        effects.commit()
        return result
    except Exception:
        effects.rollback()
        raise


@router.get(
    "/orders",
    response_model=list[OrderSchema],
    status_code=200,
    summary="List existing orders",
)
def list_orders_endpoint(
    effects: Annotated[OrdersEffects, Depends(get_orders_effects)],
) -> list[OrderSchema]:
    return handle_list_orders(effects)
