# jigspec-spec-sha256: ce7f536956ec8f1a34ebb3ef9381c99c895014a46329ae5d0ef0576b8ec2142b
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
