# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: f666d5f685ff1f49db762adce085d2d6117dc44d7fcbcfa6ff9fa8b7a1cb8892
"""SQLAlchemy 2.0 ORM models for module `shipments`."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from runtime.db import Base


class ShipmentModel(Base):
    """ORM model mapped to table `shipments`."""

    __tablename__ = "shipments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tracking_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='created')
