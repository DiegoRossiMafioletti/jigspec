# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 181ae35e49bee76bab129bdb34ecfe6aafe61fa5263f760c39462c3e6fad6e21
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
