# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: c235dbd700bfd96d1970b6bc8dc1ca4a18cbc61fa4981ce3459a1828e3960f5c
"""Effect Protocols and in-memory Fakes for module `shipping`."""

from __future__ import annotations

from typing import Protocol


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
