# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 3d9145bdd6a7d69ae6170e920f891450b35cd23377db7576cefbfce1f3dd347c
"""Hypothesis property-based tests generated from `.spec.yaml` invariants."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from generated.orders.contract import FakeOrdersEffects
from generated.orders.schema import (
    CreateOrderInput,
)
from handlers.orders import (
    handle_create_order,
)


@settings(max_examples=50, derandomize=True, database=None)
@given(
    customer_id=st.text(
        alphabet=st.characters(min_codepoint=97, max_codepoint=122),
        min_size=1,
        max_size=32,
    ),
    total=st.floats(
        min_value=0.0,
        max_value=100000.0,
        exclude_min=True,
        exclude_max=False,
        allow_nan=False,
        allow_infinity=False,
    ),
)
def test_create_order_invariants(
    customer_id: str,
    total: float,
) -> None:
    """Verify all declared invariants for `POST /orders`."""
    payload = CreateOrderInput(
        customer_id=customer_id,
        total=total,
    )
    effects = FakeOrdersEffects()
    result = handle_create_order(payload, effects)
    # Invariant: order_total_positive
    assert result.total > 0.0, (
        "Invariant 'order_total_positive' violated"
    )
    # Invariant: order_initial_status_pending
    assert result.status == "pending", (
        "Invariant 'order_initial_status_pending' violated"
    )
    # Invariant: order_customer_matches_input
    assert result.customer_id == payload.customer_id, (
        "Invariant 'order_customer_matches_input' violated"
    )
    # Invariant: order_id_non_empty
    assert bool(result.id), (
        "Invariant 'order_id_non_empty' violated"
    )
    # Invariant: order_persisted
    assert any(
        saved.id == result.id
        for saved in effects.saved_orders
    ), "Invariant 'order_persisted' violated"
    # Invariant: order_created_event_published
    assert any(
        evt.topic == "order.created"
        for evt in effects.published_events
    ), "Invariant 'order_created_event_published' violated"
