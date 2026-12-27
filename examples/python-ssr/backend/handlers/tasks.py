# jigspec-spec-sha256: c2c0b19a5dda45551b96ad18bcf1d4f6599e2604000ce40876e6e79e09905edb
"""Business logic handlers for the tasks SSR module (LLM sandbox)."""

from __future__ import annotations

from uuid import uuid4

from generated.tasks.contract import CreateTaskEffects, ListTasksEffects
from generated.tasks.schema import CreateTaskInput, TaskSchema


def handle_create_task(
    payload: CreateTaskInput,
    effects: CreateTaskEffects,
) -> TaskSchema:
    """Create an open task and persist it within the active transaction."""
    task = TaskSchema(
        id=str(uuid4()),
        title=payload.title,
        priority=payload.priority,
        status="open",
    )
    return effects.save_task(task)


def handle_list_tasks(effects: ListTasksEffects) -> list[TaskSchema]:
    """Return all persisted tasks using read-only effects."""
    return effects.list_tasks()
