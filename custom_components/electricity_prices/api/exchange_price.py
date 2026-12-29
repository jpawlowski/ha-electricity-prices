"""What the sources of exchange prices have in common: bidding zones, and prices in EUR per MWh."""

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from .account import ElectricityPricesHome
from .exceptions import ElectricityPricesApiClientTransientError
from .exchange_rate import EURO
from .interval import ElectricityPricesInterval

if TYPE_CHECKING:
    from collections.abc import Iterable

    from .exchange_rate import ElectricityPricesExchangeRates

KWH_PER_MWH = 1000

type SpotPrice = tuple[datetime, datetime, float]
"""Start and end in UTC, and the price per MWh."""


@dataclass(frozen=True, slots=True)
class ElectricityPricesZone:
    """
    A bidding zone: everybody in it has the same price at the exchange.

    Attributes:
        code: What the zone is called, the same for every source.
        name: The name users know the region by.
        country: ISO 3166-1 alpha-2 code.
        timezone: IANA name of the time zone its days run in.
        currency: ISO 4217 code of what households pay in.
        further_countries: Other countries the zone covers.

    """

    code: str
    name: str
    country: str
    timezone: str
    currency: str = EURO
    further_countries: tuple[str, ...] = ()

    @property
    def all_countries(self) -> tuple[str, ...]:
        """Return every country the zone covers."""
        return (self.country, *self.further_countries)

    def as_home(self) -> ElectricityPricesHome:
        """Return the zone as the home whose prices it holds."""
        return ElectricityPricesHome(
            id=self.code,
            name=self.name,
            timezone=self.timezone,
            country=self.country,
            currency=self.currency,
            details={"price_area_code": self.code},
        )


async def async_to_intervals(
    spot: Iterable[SpotPrice],
    zone: ElectricityPricesZone,
    rates: ElectricityPricesExchangeRates,
    *,
    currency: str = EURO,
) -> list[ElectricityPricesInterval]:
    """
    Return exchange prices per kWh in the currency of the zone. All of it is energy, and nothing else is known yet.

    Args:
        spot: The prices per MWh.
        zone: The zone they are for.
        rates: Where to look up exchange rates.
        currency: The currency of the prices, that of the zone or euro.

    Raises:
        ElectricityPricesApiClientTransientError: If the prices are in another currency, or a rate is missing.

    """
    if currency not in (EURO, zone.currency):
        msg = f"Prices for {zone.code} came in {currency} instead of {zone.currency}"
        raise ElectricityPricesApiClientTransientError(msg)
    prices = sorted(spot)
    if not prices:
        return []
    local = ZoneInfo(zone.timezone)
    days = [start.astimezone(local).date() for start, _, _ in prices]
    factors = await rates.async_get_rates(zone.currency if currency == EURO else EURO, days[0], days[-1])
    result = []
    for day, (start, end, price) in zip(days, prices, strict=True):
        amount = round(price * factors[day] / KWH_PER_MWH, 6)
        result.append(ElectricityPricesInterval(start=start, end=end, total=amount, energy=amount, tax=0.0))
    return result
