# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: b6a81e7e19205e44e3ec1e13bd0c64e3241c67824799da4db80085d32c5b3081
"""Effect Protocols, domain errors, auth actor, and in-memory Fakes for `shipping`."""

from __future__ import annotations

from typing import Protocol


class DomainError(Exception):
    """Base HTTP-agnostic domain error raised by handlers."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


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
