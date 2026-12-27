# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: ce7f536956ec8f1a34ebb3ef9381c99c895014a46329ae5d0ef0576b8ec2142b
"""Pydantic v2 contract schemas for module `shipments`."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ShipmentStatus = Literal["created", "in_transit", "delivered"]


class ShipmentSchema(BaseModel):
    """Public contract schema for `Shipment` (excludes secret fields)."""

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
