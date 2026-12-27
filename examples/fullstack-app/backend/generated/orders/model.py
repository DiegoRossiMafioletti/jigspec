# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: d7f109a54792e24f12fab6ef32cdaf1e1f2e7de16a057ca64b59c5f2a4a3f870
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
