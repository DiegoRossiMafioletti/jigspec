# jigspec-spec-sha256: f666d5f685ff1f49db762adce085d2d6117dc44d7fcbcfa6ff9fa8b7a1cb8892
"""Business logic handlers for the shipments module (LLM sandbox)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from generated.shipments.contract import CreateShipmentEffects, ListShipmentsEffects
from generated.shipments.schema import CreateShipmentInput, ShipmentSchema

_HUNDREDTH = Decimal("0.01")


def handle_create_shipment(
    payload: CreateShipmentInput,
    effects: CreateShipmentEffects,
) -> ShipmentSchema:
    """Register a shipment with 2-decimal weight precision and emit a domain event."""
    quantized_weight = payload.weight_kg.quantize(_HUNDREDTH, rounding=ROUND_HALF_UP)
    shipment = ShipmentSchema(
        id=str(uuid4()),
        tracking_ref=payload.tracking_ref,
        weight_kg=quantized_weight,
        status="created",
    )
    saved = effects.save_shipment(shipment)
    effects.publish_event(
        "shipment.created",
        {
            "shipment_id": saved.id,
            "tracking_ref": saved.tracking_ref,
            "weight_kg": str(saved.weight_kg),
            "status": saved.status,
        },
    )
    return saved


def handle_list_shipments(effects: ListShipmentsEffects) -> list[ShipmentSchema]:
    """Return all persisted shipments using read-only effects."""
    return effects.list_shipments()
