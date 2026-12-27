# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 3d9145bdd6a7d69ae6170e920f891450b35cd23377db7576cefbfce1f3dd347c
"""SQLAlchemy 2.0 ORM models for module `orders`."""

from __future__ import annotations

from sqlalchemy import Float, String
from sqlalchemy.orm import Mapped, mapped_column

from runtime.db import Base


class OrderModel(Base):
    """ORM model mapped to table `orders`."""

    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(64), nullable=False)
    total: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
