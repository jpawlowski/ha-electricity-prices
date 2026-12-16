"""Tests for the unit prices are shown in."""

import pytest

from custom_components.electricity_prices.const import CONF_PRICE_UNIT
from custom_components.electricity_prices.utils.currency import get_price_unit, get_price_unit_choice


@pytest.mark.parametrize(
    ("data", "currency", "unit", "shown"),
    [
        ({}, "EUR", "ct/kWh", 26.04),
        ({CONF_PRICE_UNIT: "base"}, "EUR", "€/kWh", 0.2604),
        ({}, "NOK", "kr/kWh", 0.2604),
        ({CONF_PRICE_UNIT: "subunit"}, "SEK", "öre/kWh", 26.04),
        # No hundredth is known for it, so the price keeps its scale and says which currency it is.
        ({CONF_PRICE_UNIT: "subunit"}, "PLN", "PLN/kWh", 0.2604),
    ],
)
def test_price_unit(data: dict[str, str], currency: str, unit: str, shown: float) -> None:
    """The choice wins over the usual unit of the currency."""
    price_unit = get_price_unit(get_price_unit_choice(data, currency), currency)

    assert (price_unit.name, price_unit.convert(0.2604)) == (unit, shown)
    assert price_unit.convert(None) is None
