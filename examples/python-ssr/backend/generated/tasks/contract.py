# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 01507f85b88cac8412f74a43a5096d7d4c54549676c9e73b47e6b56d4c18fce8
"""Effect Protocols, domain errors, auth actor, and in-memory Fakes for `tasks`."""

from __future__ import annotations

from typing import Protocol

from generated.tasks.schema import (
    TaskSchema,
)


class DomainError(Exception):
    """Base HTTP-agnostic domain error raised by handlers."""

    def __init__(
        self,
        detail: str,
        *,
        code: str | None = None,
        field: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.code = code
        self.field = field


class NotFoundError(DomainError):
    """Raised when a requested resource does not exist (mapped to HTTP 404)."""


class ConflictError(DomainError):
    """Raised when an operation violates a uniqueness or state rule (mapped to HTTP 409)."""


class ForbiddenError(DomainError):
    """Raised when an actor lacks permission for a resource (mapped to HTTP 403)."""


class ValidationDomainError(DomainError):
    """Raised when a business validation rule fails (mapped to HTTP 400)."""


class CreateTaskEffects(Protocol):
    """Permitted side-effects for `POST /tasks`."""

    def save_task(self, item: TaskSchema) -> TaskSchema: ...

    def get_task(self, item_id: str) -> TaskSchema | None: ...

    def list_tasks(self) -> list[TaskSchema]: ...

    def delete_task(self, item_id: str) -> bool: ...
    def commit(self) -> None: ...

    def rollback(self) -> None: ...


class ListTasksEffects(Protocol):
    """Permitted side-effects for `GET /tasks`."""

    def get_task(self, item_id: str) -> TaskSchema | None: ...

    def list_tasks(self) -> list[TaskSchema]: ...


class TasksEffects(Protocol):
    """Combined runtime effects Protocol for module `tasks`."""

    def save_task(self, item: TaskSchema) -> TaskSchema: ...

    def get_task(self, item_id: str) -> TaskSchema | None: ...

    def list_tasks(self) -> list[TaskSchema]: ...

    def delete_task(self, item_id: str) -> bool: ...
    def commit(self) -> None: ...

    def rollback(self) -> None: ...


class FakeTasksEffects:
    """In-memory deterministic fake implementing `TasksEffects` for testing."""

    def __init__(self) -> None:
        self.saved_tasks: list[TaskSchema] = []
        self.committed: bool = False
        self.rolled_back: bool = False

    def save_task(
        self,
        item: TaskSchema,
    ) -> TaskSchema:
        for idx, existing in enumerate(self.saved_tasks):
            if existing.id == item.id:
                self.saved_tasks[idx] = item
                return item
        self.saved_tasks.append(item)
        return item

    def get_task(
        self,
        item_id: str,
    ) -> TaskSchema | None:
        for existing in self.saved_tasks:
            if existing.id == item_id:
                return existing
        return None

    def list_tasks(self) -> list[TaskSchema]:
        return list(self.saved_tasks)

    def delete_task(
        self,
        item_id: str,
    ) -> bool:
        for idx, existing in enumerate(self.saved_tasks):
            if existing.id == item_id:
                del self.saved_tasks[idx]
                return True
        return False

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True
