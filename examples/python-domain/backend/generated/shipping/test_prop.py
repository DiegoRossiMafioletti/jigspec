# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: c235dbd700bfd96d1970b6bc8dc1ca4a18cbc61fa4981ce3459a1828e3960f5c
"""Hypothesis property-based tests generated from `.spec.yaml` invariants."""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from generated.shipping.contract import FakeShippingEffects
from generated.shipping.schema import (
    CalculateShippingInput,
)
from handlers.shipping import (
    handle_calculate_shipping,
)


@settings(max_examples=50, derandomize=True, database=None)
@given(
    base_fee=st.decimals(
        min_value=Decimal("0.01"),
        max_value=Decimal("10000.00"),
        allow_nan=False,
        allow_infinity=False,
        places=2,
    ),
    weight_kg=st.decimals(
        min_value=Decimal("0.00"),
        max_value=Decimal("1000.00"),
        allow_nan=False,
        allow_infinity=False,
        places=2,
    ),
    distance_km=st.decimals(
        min_value=Decimal("0.00"),
        max_value=Decimal("10000.00"),
        allow_nan=False,
        allow_infinity=False,
        places=2,
    ),
)
def test_calculate_shipping_invariants(
    base_fee: Decimal,
    weight_kg: Decimal,
    distance_km: Decimal,
) -> None:
    """Verify all declared invariants for `CALL /calculate_shipping`."""
    payload = CalculateShippingInput(
        base_fee=base_fee,
        weight_kg=weight_kg,
        distance_km=distance_km,
    )
    effects = FakeShippingEffects()
    result = handle_calculate_shipping(payload, effects)
    # Invariant: shipping_total_positive
    assert result.total_cost > 0.0, (
        "Invariant 'shipping_total_positive' violated"
    )
    # Invariant: shipping_covers_base_fee
    assert result.total_cost >= payload.base_fee, (
        "Invariant 'shipping_covers_base_fee' violated"
    )
    # Invariant: shipping_two_decimal_places
    assert result.total_cost == result.total_cost.quantize(
        Decimal("0.01")
    ), "Invariant 'shipping_two_decimal_places' violated"
    # Invariant: quote_id_non_empty
    assert bool(result.quote_id), (
        "Invariant 'quote_id_non_empty' violated"
    )
    # Invariant: shipping_is_idempotent
    repeat_effects = FakeShippingEffects()
    repeat_result = handle_calculate_shipping(payload, repeat_effects)
    assert result == repeat_result, (
        "Invariant 'shipping_is_idempotent' violated"
    )
