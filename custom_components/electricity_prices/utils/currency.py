"""Price units, and which of them a channel shows."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import CONF_PRICE_UNIT, PRICE_UNIT_BASE, PRICE_UNIT_SUBUNIT
from homeassistant.const import UnitOfEnergy

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any

# Symbol of the currency and of its hundredth.
CURRENCY_SYMBOLS = {
    "EUR": ("€", "ct"),
    "NOK": ("kr", "øre"),
    "SEK": ("kr", "öre"),
    "DKK": ("kr", "øre"),
    "USD": ("$", "¢"),
    "GBP": ("£", "p"),
}

# Where electricity prices are usually quoted in the hundredth.
SUBUNIT_CURRENCIES = {"EUR"}


@dataclass(frozen=True, slots=True)
class ElectricityPricesPriceUnit:
    """A unit prices are shown in; everything else computes in the currency's base unit."""

    name: str
    factor: int
    precision: int

    def convert(self, price: float | None) -> float | None:
        """Return a price given in the base unit in this unit."""
        return None if price is None else round(price * self.factor, self.precision)


def get_price_unit_choice(data: Mapping[str, Any], currency: str | None) -> str | None:
    """Return the unit chosen for a channel, or the usual one of its currency; None while that is unknown."""
    if choice := data.get(CONF_PRICE_UNIT):
        return choice
    if currency is None:
        return None
    return PRICE_UNIT_SUBUNIT if currency in SUBUNIT_CURRENCIES else PRICE_UNIT_BASE


def get_price_unit(choice: str | None, currency: str) -> ElectricityPricesPriceUnit:
    """Return the unit of a price per kWh. A currency without a known hundredth keeps its ISO code and base unit."""
    symbol, subunit = CURRENCY_SYMBOLS.get(currency, (currency, None))
    if choice == PRICE_UNIT_SUBUNIT and subunit:
        return ElectricityPricesPriceUnit(f"{subunit}/{UnitOfEnergy.KILO_WATT_HOUR}", 100, 2)
    return ElectricityPricesPriceUnit(f"{symbol}/{UnitOfEnergy.KILO_WATT_HOUR}", 1, 4)
