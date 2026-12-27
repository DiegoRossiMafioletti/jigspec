# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 7832756cf583252f18c23f9d5db0d1d8f46c429fa645dbeb3cbc8177b9cdbd0a
"""Pydantic v2 contract schemas for module `orders`."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

OrderStatus = Literal["pending", "paid", "cancelled"]


class OrderSchema(BaseModel):
    """Public contract schema for `Order` (excludes secret fields)."""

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
