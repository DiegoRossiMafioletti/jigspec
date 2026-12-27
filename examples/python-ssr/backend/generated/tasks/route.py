# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: c2c0b19a5dda45551b96ad18bcf1d4f6599e2604000ce40876e6e79e09905edb
"""FastAPI router with automatic transaction lifecycle & domain error mapping."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from generated.tasks.contract import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    TasksEffects,
    ValidationDomainError,
)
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
    except NotFoundError as exc:
        effects.rollback()
        raise HTTPException(status_code=404, detail=exc.detail) from exc
    except ConflictError as exc:
        effects.rollback()
        raise HTTPException(status_code=409, detail=exc.detail) from exc
    except ForbiddenError as exc:
        effects.rollback()
        raise HTTPException(status_code=403, detail=exc.detail) from exc
    except ValidationDomainError as exc:
        effects.rollback()
        raise HTTPException(status_code=400, detail=exc.detail) from exc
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
    try:
        result = handle_list_tasks(effects)
        return result
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.detail) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=exc.detail) from exc
    except ForbiddenError as exc:
        raise HTTPException(status_code=403, detail=exc.detail) from exc
    except ValidationDomainError as exc:
        raise HTTPException(status_code=400, detail=exc.detail) from exc
