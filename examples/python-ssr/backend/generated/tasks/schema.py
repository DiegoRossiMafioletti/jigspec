# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: d2c8bcfadbbf4ff7b1042ade8aff2688ab6b1fa6d9db538b940699130210ef73
"""Pydantic v2 contract schemas for module `tasks`."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TaskPriority = Literal["low", "medium", "high"]

TaskStatus = Literal["open", "done"]


class TaskSchema(BaseModel):
    """Contract schema for `Task`."""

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
