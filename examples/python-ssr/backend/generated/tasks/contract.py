# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: d2c8bcfadbbf4ff7b1042ade8aff2688ab6b1fa6d9db538b940699130210ef73
"""Effect Protocols and in-memory Fakes for module `tasks`."""

from __future__ import annotations

from typing import Protocol

from generated.tasks.schema import (
    TaskSchema,
)


class CreateTaskEffects(Protocol):
    """Permitted side-effects for `POST /tasks`."""

    def save_task(self, item: TaskSchema) -> TaskSchema: ...

    def list_tasks(self) -> list[TaskSchema]: ...
    def commit(self) -> None: ...

    def rollback(self) -> None: ...


class ListTasksEffects(Protocol):
    """Permitted side-effects for `GET /tasks`."""

    def list_tasks(self) -> list[TaskSchema]: ...


class TasksEffects(Protocol):
    """Combined runtime effects Protocol for module `tasks`."""

    def save_task(self, item: TaskSchema) -> TaskSchema: ...

    def list_tasks(self) -> list[TaskSchema]: ...
    def commit(self) -> None: ...

    def rollback(self) -> None: ...


class FakeTasksEffects:
    """In-memory deterministic fake implementing `TasksEffects` for testing."""

    def __init__(self) -> None:
        self.saved_tasks: list[TaskSchema] = []
        self.committed: bool = False
        self.rolled_back: bool = False

    def save_task(self, item: TaskSchema) -> TaskSchema:
        self.saved_tasks.append(item)
        return item

    def list_tasks(self) -> list[TaskSchema]:
        return list(self.saved_tasks)

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True
