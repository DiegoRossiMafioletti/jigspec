# jigspec-spec-sha256: b6a81e7e19205e44e3ec1e13bd0c64e3241c67824799da4db80085d32c5b3081
"""Pure-Python shipping cost calculator (LLM sandbox, zero I/O)."""

from __future__ import annotations

import hashlib
from decimal import ROUND_HALF_UP, Decimal

from generated.shipping.contract import CalculateShippingEffects
from generated.shipping.schema import CalculateShippingInput, ShippingQuoteSchema

_RATE_PER_KG = Decimal("0.125")
_RATE_PER_KM = Decimal("0.035")
_CENT = Decimal("0.01")


def handle_calculate_shipping(
    payload: CalculateShippingInput,
    effects: CalculateShippingEffects,
) -> ShippingQuoteSchema:
    """Compute a deterministic, quantized shipping quote from weight and distance."""
    _ = effects  # Pure domain operation declares no side-effects.
    weight_surcharge = payload.weight_kg * _RATE_PER_KG
    distance_surcharge = payload.distance_km * _RATE_PER_KM
    raw_total = payload.base_fee + weight_surcharge + distance_surcharge
    total_cost = raw_total.quantize(_CENT, rounding=ROUND_HALF_UP)

    digest_input = (
        f"{payload.base_fee}:{payload.weight_kg}:{payload.distance_km}".encode()
    )
    quote_id = hashlib.sha256(digest_input).hexdigest()[:32]

    return ShippingQuoteSchema(
        quote_id=quote_id,
        base_fee=payload.base_fee,
        weight_kg=payload.weight_kg,
        distance_km=payload.distance_km,
        total_cost=total_cost,
    )
