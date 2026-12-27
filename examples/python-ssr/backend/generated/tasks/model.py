# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 181ae35e49bee76bab129bdb34ecfe6aafe61fa5263f760c39462c3e6fad6e21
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
