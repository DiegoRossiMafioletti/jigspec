# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 7832756cf583252f18c23f9d5db0d1d8f46c429fa645dbeb3cbc8177b9cdbd0a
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
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='pending')
