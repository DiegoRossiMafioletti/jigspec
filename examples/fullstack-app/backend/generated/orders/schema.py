# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 3d9145bdd6a7d69ae6170e920f891450b35cd23377db7576cefbfce1f3dd347c
"""Pydantic v2 contract schemas for module `orders`."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

OrderStatus = Literal["pending", "paid", "cancelled"]


class OrderSchema(BaseModel):
    """Contract schema for `Order`."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    customer_id: str = Field(min_length=1, max_length=64)
    total: float = Field(gt=0.0)
    status: OrderStatus = Field(default='pending')


class CreateOrderInput(BaseModel):
    """Input payload schema for `POST /orders`."""

    model_config = ConfigDict(extra="forbid")

    customer_id: str = Field(min_length=1, max_length=64)
    total: float = Field(gt=0.0)
