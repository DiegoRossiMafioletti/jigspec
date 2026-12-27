"""SQLAlchemy 2.0 engine and session configuration."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

_DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "orders.db"
# TODO(security): In production, configure an external database over mTLS with a
# least-privilege DB user and never use local SQLite files or admin accounts.
DATABASE_URL = os.environ.get("JIGSPEC_DATABASE_URL", f"sqlite:///{_DEFAULT_DB_PATH}")


class Base(DeclarativeBase):
    """Shared declarative base for generated SQLAlchemy 2.0 models."""


engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, class_=Session)


def init_db() -> None:
    """Create database tables for all registered generated models."""
    # Import generated models so metadata is populated before create_all.
    import generated.orders.model  # noqa: F401  # pyright: ignore[reportUnusedImport]

    Base.metadata.create_all(bind=engine)
