# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: a62ae007a787801182a2b51f57322ba56d4392315f09f5e9b23422310c6c2fad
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
