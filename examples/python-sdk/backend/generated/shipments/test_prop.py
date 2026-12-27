# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: d935ffa536a1eb9fe0173fc83c8fe7532b801cb3aa2716ab98ae0b45f4a03f19
"""Hypothesis property-based tests generated from `.spec.yaml` invariants."""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from generated.shipments.contract import FakeShipmentsEffects
from generated.shipments.schema import (
    CreateShipmentInput,
)
from handlers.shipments import (
    handle_create_shipment,
)


@settings(max_examples=50, derandomize=True, database=None)
@given(
    tracking_ref=st.text(
        alphabet=st.characters(min_codepoint=97, max_codepoint=122),
        min_size=1,
        max_size=32,
    ),
    weight_kg=st.decimals(
        min_value=Decimal("0.01"),
        max_value=Decimal("10000.00"),
        allow_nan=False,
        allow_infinity=False,
        places=2,
    ),
)
def test_create_shipment_invariants(
    tracking_ref: str,
    weight_kg: Decimal,
) -> None:
    """Verify all declared invariants for `POST /shipments`."""
    payload = CreateShipmentInput(
        tracking_ref=tracking_ref,
        weight_kg=weight_kg,
    )
    effects = FakeShipmentsEffects()
    result = handle_create_shipment(payload, effects)
    # Invariant: shipment_weight_positive
    assert result.weight_kg > 0.0, (
        "Invariant 'shipment_weight_positive' violated"
    )
    # Invariant: shipment_weight_two_decimals
    assert result.weight_kg == result.weight_kg.quantize(
        Decimal("0.01")
    ), "Invariant 'shipment_weight_two_decimals' violated"
    # Invariant: shipment_initial_status_created
    assert result.status == "created", (
        "Invariant 'shipment_initial_status_created' violated"
    )
    # Invariant: shipment_tracking_matches_input
    assert result.tracking_ref == payload.tracking_ref, (
        "Invariant 'shipment_tracking_matches_input' violated"
    )
    # Invariant: shipment_persisted
    assert any(
        saved.id == result.id
        for saved in effects.saved_shipments
    ), "Invariant 'shipment_persisted' violated"
    # Invariant: shipment_created_event_published
    assert any(
        evt.topic == "shipment.created"
        for evt in effects.published_events
    ), "Invariant 'shipment_created_event_published' violated"
