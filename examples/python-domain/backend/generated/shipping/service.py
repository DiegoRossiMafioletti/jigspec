# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: b6a81e7e19205e44e3ec1e13bd0c64e3241c67824799da4db80085d32c5b3081
"""Pure-Python domain service facade for module `shipping` (no HTTP/ORM required)."""

from __future__ import annotations

from generated.shipping.contract import (
    CalculateShippingEffects,
    FakeShippingEffects,
)
from generated.shipping.schema import (
    CalculateShippingInput,
    ShippingQuoteSchema,
)
from handlers.shipping import (
    handle_calculate_shipping,
)


def run_calculate_shipping(
    payload: CalculateShippingInput,
    effects: CalculateShippingEffects | None = None,
) -> ShippingQuoteSchema:
    """Execute domain operation `calculate_shipping` against validated schemas and effects."""
    active_effects: CalculateShippingEffects = (
        effects if effects is not None else FakeShippingEffects()
    )
    return handle_calculate_shipping(payload, active_effects)
