"""SQLAlchemy 2.0 database engine and session factory for python-sdk."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

_DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "shipments.db"
# TODO(security): Use a managed database over mTLS with a least-privilege user in production.
DATABASE_URL = os.environ.get("JIGSPEC_SDK_DATABASE_URL", f"sqlite:///{_DEFAULT_DB_PATH}")


class Base(DeclarativeBase):
    """Shared declarative base for generated SQLAlchemy 2.0 models."""


engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, class_=Session)


def init_db() -> None:
    """Create database tables for all generated models."""
    import generated.shipments.model  # noqa: F401  # pyright: ignore[reportUnusedImport]

    Base.metadata.create_all(bind=engine)
