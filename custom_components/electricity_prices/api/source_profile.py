"""What a price source says about itself, so that the setup can tell users which one suits them."""

from dataclasses import dataclass
from enum import StrEnum

from .zones import ZONES


class ElectricityPricesReservation(StrEnum):
    """Why a source is to be used with care."""

    UNTESTED = "untested"
    """It is new and has not been tried against the real service."""

    TERMS = "terms"
    """The terms of its service do not allow this use. It is never recommended while another source fits."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesSourceProfile:
    """
    The properties of a source that decide whom it suits.

    Whether it needs an account follows from its `credentials`, and whether it delivers the finished price from its
    `price_basis()`.

    Attributes:
        supplier: The brand whose customers alone can use it, or None if anybody can.
        countries: Where the supplier's customers are, or None if that is not limited. Ignored for a source with zones.
        zones: The codes of the bidding zones it has, for a source of exchange prices.
        has_past_days: Whether it can deliver days it has not collected itself.
        reservations: Why to use it with care.

    """

    supplier: str | None = None
    countries: frozenset[str] | None = None
    zones: frozenset[str] = frozenset()
    has_past_days: bool = True
    reservations: frozenset[ElectricityPricesReservation] = frozenset()

    def covers(self, country: str) -> bool:
        """Return whether the source has anything for a country."""
        if self.zones:
            return bool(self.zones_in(country))
        return self.countries is None or country in self.countries

    def zones_in(self, country: str) -> tuple[str, ...]:
        """Return the zones of the source in a country, in the order of the zones."""
        return tuple(code for code, zone in ZONES.items() if code in self.zones and country in zone.all_countries)

    def lacks_zones_in(self, country: str) -> bool:
        """Return whether the country has a zone the source does not have."""
        return bool(self.zones) and any(
            country in zone.all_countries and code not in self.zones for code, zone in ZONES.items()
        )
