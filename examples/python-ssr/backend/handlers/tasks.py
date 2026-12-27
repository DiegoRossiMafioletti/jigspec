# jigspec-spec-sha256: 01507f85b88cac8412f74a43a5096d7d4c54549676c9e73b47e6b56d4c18fce8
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
