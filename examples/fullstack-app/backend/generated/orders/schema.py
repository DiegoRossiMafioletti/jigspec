# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 70782e6ae13164d24dc9ab5216100053f1ae3bf50e8221c4512b7af0b8294857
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
