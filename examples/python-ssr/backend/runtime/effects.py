"""Concrete SQLAlchemy 2.0 effects for the python-ssr tasks module."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Literal, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from generated.tasks.contract import TasksEffects
from generated.tasks.model import TaskModel
from generated.tasks.schema import TaskPriority, TaskSchema, TaskStatus
from runtime.db import SessionLocal

_VALID_PRIORITIES: set[str] = {"low", "medium", "high"}
_VALID_STATUSES: set[str] = {"open", "done"}


def _to_priority(raw: str) -> TaskPriority:
    if raw not in _VALID_PRIORITIES:
        raise ValueError(f"Unexpected persisted priority: {raw!r}")
    return cast(Literal["low", "medium", "high"], raw)


def _to_status(raw: str) -> TaskStatus:
    if raw not in _VALID_STATUSES:
        raise ValueError(f"Unexpected persisted status: {raw!r}")
    return cast(Literal["open", "done"], raw)


class SqlAlchemyTasksEffects:
    """Concrete transactional effects backed by SQLAlchemy ORM."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save_task(self, item: TaskSchema) -> TaskSchema:
        record = TaskModel(
            id=item.id,
            title=item.title,
            priority=item.priority,
            status=item.status,
        )
        self._session.add(record)
        self._session.flush()
        return TaskSchema(
            id=record.id,
            title=record.title,
            priority=_to_priority(record.priority),
            status=_to_status(record.status),
        )

    def get_task(self, item_id: str) -> TaskSchema | None:
        row = self._session.get(TaskModel, item_id)
        if row is None:
            return None
        return TaskSchema(
            id=row.id,
            title=row.title,
            priority=_to_priority(row.priority),
            status=_to_status(row.status),
        )

    def list_tasks(self) -> list[TaskSchema]:
        rows = self._session.scalars(select(TaskModel)).all()
        return [
            TaskSchema(
                id=row.id,
                title=row.title,
                priority=_to_priority(row.priority),
                status=_to_status(row.status),
            )
            for row in rows
        ]

    def delete_task(self, item_id: str) -> bool:
        row = self._session.get(TaskModel, item_id)
        if row is None:
            return False
        self._session.delete(row)
        self._session.flush()
        return True

    def commit(self) -> None:
        self._session.commit()

    def rollback(self) -> None:
        self._session.rollback()


def get_tasks_effects() -> Iterator[TasksEffects]:
    """FastAPI dependency yielding transactional `TasksEffects`."""
    session = SessionLocal()
    try:
        yield SqlAlchemyTasksEffects(session=session)
    finally:
        session.close()
