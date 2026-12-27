"""Minimal runnable demo invoking the generated pure-Python domain service."""

from __future__ import annotations

from decimal import Decimal

from generated.shipping.schema import CalculateShippingInput
from generated.shipping.service import run_calculate_shipping


def main() -> None:
    quote = run_calculate_shipping(
        CalculateShippingInput(
            base_fee=Decimal("10.00"),
            weight_kg=Decimal("4.50"),
            distance_km=Decimal("120.00"),
        )
    )
    print(quote.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
