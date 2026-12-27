# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: d935ffa536a1eb9fe0173fc83c8fe7532b801cb3aa2716ab98ae0b45f4a03f19
"""FastAPI router with automatic transaction lifecycle for module `shipments`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from generated.shipments.contract import ShipmentsEffects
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
    return handle_list_shipments(effects)
