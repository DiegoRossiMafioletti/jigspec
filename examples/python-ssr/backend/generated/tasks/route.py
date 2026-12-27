# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: d2c8bcfadbbf4ff7b1042ade8aff2688ab6b1fa6d9db538b940699130210ef73
"""FastAPI router with automatic transaction lifecycle for module `tasks`."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from generated.tasks.contract import TasksEffects
from generated.tasks.schema import (
    CreateTaskInput,
    TaskSchema,
)
from handlers.tasks import (
    handle_create_task,
    handle_list_tasks,
)
from runtime.effects import get_tasks_effects

router = APIRouter(tags=["tasks"])


@router.post(
    "/tasks",
    response_model=TaskSchema,
    status_code=201,
    summary="Create a new task",
)
def create_task_endpoint(
    payload: CreateTaskInput,
    effects: Annotated[TasksEffects, Depends(get_tasks_effects)],
) -> TaskSchema:
    try:
        result = handle_create_task(payload, effects)
        effects.commit()
        return result
    except Exception:
        effects.rollback()
        raise


@router.get(
    "/tasks",
    response_model=list[TaskSchema],
    status_code=200,
    summary="List all tasks",
)
def list_tasks_endpoint(
    effects: Annotated[TasksEffects, Depends(get_tasks_effects)],
) -> list[TaskSchema]:
    return handle_list_tasks(effects)
