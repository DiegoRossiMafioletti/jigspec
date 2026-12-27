# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: a62ae007a787801182a2b51f57322ba56d4392315f09f5e9b23422310c6c2fad
"""Effect Protocols, domain errors, auth actor, and in-memory Fakes for `shipping`."""

from __future__ import annotations

from typing import Protocol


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


class CalculateShippingEffects(Protocol):
    """Permitted side-effects for `CALL /calculate_shipping`."""

    pass


class ShippingEffects(Protocol):
    """Combined runtime effects Protocol for module `shipping`."""

    pass


class FakeShippingEffects:
    """In-memory deterministic fake implementing `ShippingEffects` for testing."""

    def __init__(self) -> None:
        pass
