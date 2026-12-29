"""What the prices of a source contain, so that the integration asks only for the rest."""

from dataclasses import dataclass
from enum import StrEnum


class ElectricityPricesPricePart(StrEnum):
    """A part a price can contain, with the same words as the components a user enters."""

    GRID_FEE = "grid_fee"
    ENERGY_TAX = "energy_tax"
    LEVY = "levy"
    MARGIN = "margin"
    VAT = "vat"


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesPriceBasis:
    """
    What the prices of a home are.

    Attributes:
        includes: The parts `total` contains beside the energy, as far as the household pays them per kWh.
        has_exchange_price: Whether `energy` is the net price at the exchange.
        confirmed: Whether that was checked against real prices or a statement of the source.

    """

    includes: frozenset[ElectricityPricesPricePart] = frozenset()
    has_exchange_price: bool = False
    confirmed: bool = True


ALL_PARTS = frozenset(ElectricityPricesPricePart)
