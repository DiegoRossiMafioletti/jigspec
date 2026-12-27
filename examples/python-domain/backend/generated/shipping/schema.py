# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: c235dbd700bfd96d1970b6bc8dc1ca4a18cbc61fa4981ce3459a1828e3960f5c
"""Pydantic v2 contract schemas for module `shipping`."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class ShippingQuoteSchema(BaseModel):
    """Contract schema for `ShippingQuote`."""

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
