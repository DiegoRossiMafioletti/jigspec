# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 70782e6ae13164d24dc9ab5216100053f1ae3bf50e8221c4512b7af0b8294857
"""FastAPI router with automatic transaction lifecycle & domain error mapping."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from generated.orders.contract import (
    ConflictError,
    DomainError,
    ForbiddenError,
    NotFoundError,
    OrdersEffects,
    ValidationDomainError,
)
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


def _error_detail(exc: DomainError) -> str | dict[str, str | None]:
    if exc.code is not None or exc.field is not None:
        return {"detail": exc.detail, "code": exc.code, "field": exc.field}
    return exc.detail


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
    except NotFoundError as exc:
        effects.rollback()
        raise HTTPException(status_code=404, detail=_error_detail(exc)) from exc
    except ConflictError as exc:
        effects.rollback()
        raise HTTPException(status_code=409, detail=_error_detail(exc)) from exc
    except ForbiddenError as exc:
        effects.rollback()
        raise HTTPException(status_code=403, detail=_error_detail(exc)) from exc
    except ValidationDomainError as exc:
        effects.rollback()
        raise HTTPException(status_code=400, detail=_error_detail(exc)) from exc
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
    try:
        result = handle_list_orders(effects)
        return result
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=_error_detail(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=_error_detail(exc)) from exc
    except ForbiddenError as exc:
        raise HTTPException(status_code=403, detail=_error_detail(exc)) from exc
    except ValidationDomainError as exc:
        raise HTTPException(status_code=400, detail=_error_detail(exc)) from exc
