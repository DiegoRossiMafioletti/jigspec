# jigspec-spec-sha256: 181ae35e49bee76bab129bdb34ecfe6aafe61fa5263f760c39462c3e6fad6e21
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
