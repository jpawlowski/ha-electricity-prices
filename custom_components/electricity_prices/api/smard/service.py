"""
SMARD as a service of exchange prices.

It has hourly prices before the change to quarter hours and quarter-hourly ones since. What it lacks is noticed by the
price source "Exchange prices", which asks the next chosen service for it.
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any, override
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientError
from custom_components.electricity_prices.api.exchange_price import async_to_intervals
from custom_components.electricity_prices.api.exchange_rate import ElectricityPricesExchangeRates
from custom_components.electricity_prices.api.exchange_service import ElectricityPricesExchangeService

from .client import ElectricityPricesSmardClient, ElectricityPricesSmardSeries
from .zones import SMARD_IDS

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import aiohttp

    from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone, SpotPrice
    from custom_components.electricity_prices.api.interval import ElectricityPricesInterval

QUARTER_HOUR = timedelta(minutes=15)
# The first delivery day of quarter-hourly day-ahead prices; hourly ones before are in a series of their own
QUARTER_HOURLY_SINCE = date(2025, 10, 1)
MARKET_TIMEZONE = ZoneInfo("Europe/Brussels")
# When the prices of the next day are published. That SMARD has them by then is assumed, not documented
PUBLISHED_AT = time(13)


class ElectricityPricesSmardService(ElectricityPricesExchangeService):
    """Day-ahead prices for the zones anybody may use."""

    key = "smard"
    name = "SMARD"
    data_credit = "Bundesnetzagentur | SMARD.de (CC BY 4.0)"
    zones = frozenset(SMARD_IDS)

    @override
    def __init__(
        self,
        credentials: Mapping[str, Any],
        *,
        session: aiohttp.ClientSession,
        user_agent: str,
        now: Callable[[], datetime],
    ) -> None:
        self._smard = ElectricityPricesSmardClient(session, user_agent, now)
        self._rates = ElectricityPricesExchangeRates(session, user_agent)

    @override
    async def async_get_prices(
        self, zone: ElectricityPricesZone, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """Return the prices between start and end, converted to the currency of the zone."""
        # Two times of one zone are compared by the clock on the wall, which repeats an hour in autumn
        start, end = start.astimezone(UTC), end.astimezone(UTC)
        if start >= end:
            msg = f"Invalid time range: start ({start}) must be before end ({end})"
            raise ElectricityPricesApiClientError(msg)
        return await async_to_intervals(await self._async_get_spot_prices(zone, start, end), zone, self._rates)

    async def _async_get_spot_prices(
        self, zone: ElectricityPricesZone, start: datetime, end: datetime
    ) -> list[SpotPrice]:
        """Return the prices per megawatt hour, hourly ones before the change to quarter hours."""
        change = datetime.combine(QUARTER_HOURLY_SINCE, time(), ZoneInfo(zone.timezone)).astimezone(UTC)
        result: list[SpotPrice] = []
        for resolution, step, first, last in (
            ("hour", timedelta(hours=1), start, min(end, change)),
            ("quarterhour", QUARTER_HOUR, max(start, change), end),
        ):
            if first < last:
                series = ElectricityPricesSmardSeries(SMARD_IDS[zone.code], "DE", resolution, step)
                values = await self._smard.async_get_values(series, first, last, due=_due)
                result += [(moment, moment + step, value) for moment, value in values]
        return result


def _due(moment: datetime) -> datetime:
    """Return from when the price of a moment can be expected: after the auction of the day before."""
    day = moment.astimezone(MARKET_TIMEZONE).date() - timedelta(days=1)
    return datetime.combine(day, PUBLISHED_AT, MARKET_TIMEZONE)
