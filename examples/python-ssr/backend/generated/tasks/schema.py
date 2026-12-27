# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 01507f85b88cac8412f74a43a5096d7d4c54549676c9e73b47e6b56d4c18fce8
"""Pydantic v2 contract schemas for module `tasks`."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TaskPriority = Literal["low", "medium", "high"]
TaskStatus = Literal["open", "done"]


class TaskSchema(BaseModel):
    """Public contract schema for `Task` (excludes secret fields)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str = Field(min_length=1, max_length=120)
    priority: TaskPriority = Field(default='medium')
    status: TaskStatus = Field(default='open')


class CreateTaskInput(BaseModel):
    """Input payload schema for `POST /tasks`."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120)
    priority: Literal['low', 'medium', 'high']
