# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: f666d5f685ff1f49db762adce085d2d6117dc44d7fcbcfa6ff9fa8b7a1cb8892
"""FastAPI router with automatic transaction lifecycle & domain error mapping."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from generated.shipments.contract import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ShipmentsEffects,
    ValidationDomainError,
)
from generated.shipments.schema import (
    CreateShipmentInput,
    ShipmentSchema,
)
from handlers.shipments import (
    handle_create_shipment,
    handle_list_shipments,
)
from runtime.effects import get_shipments_effects

router = APIRouter(tags=["shipments"])


@router.post(
    "/shipments",
    response_model=ShipmentSchema,
    status_code=201,
    summary="Register a new shipment",
)
def create_shipment_endpoint(
    payload: CreateShipmentInput,
    effects: Annotated[ShipmentsEffects, Depends(get_shipments_effects)],
) -> ShipmentSchema:
    try:
        result = handle_create_shipment(payload, effects)
        effects.commit()
        return result
    except NotFoundError as exc:
        effects.rollback()
        raise HTTPException(status_code=404, detail=exc.detail) from exc
    except ConflictError as exc:
        effects.rollback()
        raise HTTPException(status_code=409, detail=exc.detail) from exc
    except ForbiddenError as exc:
        effects.rollback()
        raise HTTPException(status_code=403, detail=exc.detail) from exc
    except ValidationDomainError as exc:
        effects.rollback()
        raise HTTPException(status_code=400, detail=exc.detail) from exc
    except Exception:
        effects.rollback()
        raise


@router.get(
    "/shipments",
    response_model=list[ShipmentSchema],
    status_code=200,
    summary="List persisted shipments",
)
def list_shipments_endpoint(
    effects: Annotated[ShipmentsEffects, Depends(get_shipments_effects)],
) -> list[ShipmentSchema]:
    try:
        result = handle_list_shipments(effects)
        return result
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.detail) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=exc.detail) from exc
    except ForbiddenError as exc:
        raise HTTPException(status_code=403, detail=exc.detail) from exc
    except ValidationDomainError as exc:
        raise HTTPException(status_code=400, detail=exc.detail) from exc
