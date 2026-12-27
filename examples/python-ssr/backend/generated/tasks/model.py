# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: c2c0b19a5dda45551b96ad18bcf1d4f6599e2604000ce40876e6e79e09905edb
"""SQLAlchemy 2.0 ORM models for module `tasks`."""

from __future__ import annotations

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from runtime.db import Base


class TaskModel(Base):
    """ORM model mapped to table `tasks`."""

    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    priority: Mapped[str] = mapped_column(String(32), nullable=False, default='medium')
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='open')
