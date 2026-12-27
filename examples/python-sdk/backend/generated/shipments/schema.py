# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: d935ffa536a1eb9fe0173fc83c8fe7532b801cb3aa2716ab98ae0b45f4a03f19
"""Pydantic v2 contract schemas for module `shipments`."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ShipmentStatus = Literal["created", "in_transit", "delivered"]


class ShipmentSchema(BaseModel):
    """Contract schema for `Shipment`."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    tracking_ref: str = Field(min_length=1, max_length=64)
    weight_kg: Decimal = Field(gt=0.0)
    status: ShipmentStatus = Field(default='created')


class CreateShipmentInput(BaseModel):
    """Input payload schema for `POST /shipments`."""

    model_config = ConfigDict(extra="forbid")

    tracking_ref: str = Field(min_length=1, max_length=64)
    weight_kg: Decimal = Field(gt=0.0, le=10000.0)
