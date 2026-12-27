# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 8b78b0d0f3437eb686c4dfa026a7ee1c5f490dcd53817b6d929c5baa1877ff19
"""Pydantic v2 contract schemas for module `shipping`."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class ShippingQuoteSchema(BaseModel):
    """Public contract schema for `ShippingQuote` (excludes secret fields)."""

    model_config = ConfigDict(from_attributes=True)

    quote_id: str
    base_fee: Decimal = Field(gt=0.0)
    weight_kg: Decimal = Field(ge=0.0, le=1000.0)
    distance_km: Decimal = Field(ge=0.0, le=10000.0)
    total_cost: Decimal = Field(gt=0.0)


class CalculateShippingInput(BaseModel):
    """Input payload schema for `CALL /calculate_shipping`."""

    model_config = ConfigDict(extra="forbid")

    base_fee: Decimal = Field(gt=0.0, le=10000.0)
    weight_kg: Decimal = Field(ge=0.0, le=1000.0)
    distance_km: Decimal = Field(ge=0.0, le=10000.0)
