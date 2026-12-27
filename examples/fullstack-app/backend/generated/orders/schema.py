# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: d7f109a54792e24f12fab6ef32cdaf1e1f2e7de16a057ca64b59c5f2a4a3f870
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
