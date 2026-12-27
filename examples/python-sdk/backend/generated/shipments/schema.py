# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: f666d5f685ff1f49db762adce085d2d6117dc44d7fcbcfa6ff9fa8b7a1cb8892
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
