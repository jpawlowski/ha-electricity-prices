"""
SMARD as a service of exchange prices, with Energy-Charts as a reserve.

Both publish the results of the same auction. Energy-Charts is only asked where SMARD failed or has a gap, so that it
costs nothing while SMARD delivers. After a failure it is left alone for a day, or for an hour while SMARD fails or
today lacks prices.
"""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
import logging
from typing import TYPE_CHECKING, Any, ClassVar, override
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
)
from custom_components.electricity_prices.api.exchange_price import async_to_intervals
from custom_components.electricity_prices.api.exchange_rate import ElectricityPricesExchangeRates
from custom_components.electricity_prices.api.exchange_service import ElectricityPricesExchangeService

from .client import ElectricityPricesSmardClient, ElectricityPricesSmardSeries
from .energy_charts import QUARTER_HOUR, async_get_energy_charts_prices
from .zones import SMARD_IDS

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import aiohttp

    from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone, SpotPrice
    from custom_components.electricity_prices.api.interval import ElectricityPricesInterval

_LOGGER = logging.getLogger(__name__)

RESERVE = "energy_charts"
# How long Energy-Charts is left alone after it failed, and how long while its prices are needed now
PAUSE_AFTER_FAILURE = timedelta(days=1)
PAUSE_WHILE_NEEDED = timedelta(hours=1)

# The first delivery day of quarter-hourly day-ahead prices; hourly ones before are in a series of their own
QUARTER_HOURLY_SINCE = date(2025, 10, 1)
MARKET_TIMEZONE = ZoneInfo("Europe/Brussels")
# When the prices of the next day are published. That SMARD has them by then is assumed, not documented
PUBLISHED_AT = time(13)
# From then on a tomorrow that SMARD does not have is a gap
OVERDUE_AT = time(14)


class ElectricityPricesSmardService(ElectricityPricesExchangeService):
    """Day-ahead prices for the zones anybody may use, from SMARD and in reserve from Energy-Charts."""

    key = "smard"
    name = "SMARD"
    data_credit = "Bundesnetzagentur | SMARD.de (CC BY 4.0)"
    reserves: ClassVar[Mapping[str, tuple[str, str]]] = {RESERVE: ("Energy-Charts", "Energy-Charts.info")}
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
        self._session = session
        self._user_agent = user_agent
        self._now = now
        self._smard = ElectricityPricesSmardClient(session, user_agent, now)
        self._rates = ElectricityPricesExchangeRates(session, user_agent)
        # When Energy-Charts last failed, and how long it asked to be left alone
        self._reserve_failed: tuple[datetime, timedelta] | None = None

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
        failure: ElectricityPricesApiClientError | None = None
        prices: list[SpotPrice] = []
        try:
            prices = await self._async_get_from_smard(zone, start, end)
        except ElectricityPricesApiClientError as error:
            failure = error

        gaps = _find_gaps(zone, start, end, prices, self._now())
        needed = failure is not None or _touches_today(zone, gaps, self._now())
        reserve = await self._async_get_from_reserve(zone, gaps, needed=needed)
        result = await async_to_intervals(prices, zone, self._rates)
        result += [
            replace(interval, delivered_by=RESERVE) for interval in await async_to_intervals(reserve, zone, self._rates)
        ]
        if failure and not result:
            raise failure
        if failure:
            _LOGGER.info("SMARD failed, Energy-Charts stands in: %s", failure)
        return sorted(result, key=lambda interval: interval.start)

    async def _async_get_from_smard(
        self, zone: ElectricityPricesZone, start: datetime, end: datetime
    ) -> list[SpotPrice]:
        """Return the prices of SMARD, hourly ones before the change to quarter hours."""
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

    async def _async_get_from_reserve(
        self, zone: ElectricityPricesZone, gaps: list[tuple[datetime, datetime]], *, needed: bool
    ) -> list[SpotPrice]:
        """
        Return what Energy-Charts has for the gaps.

        A failure of it is none here: what SMARD delivered is better than nothing, and without that SMARD's error says
        more.
        """
        if not gaps:
            return []
        if self._reserve_failed is not None:
            failed, asked_for = self._reserve_failed
            if self._now() < failed + max(PAUSE_WHILE_NEEDED if needed else PAUSE_AFTER_FAILURE, asked_for):
                return []
        result: list[SpotPrice] = []
        try:
            for first, last in _join_near(gaps):
                other = await async_get_energy_charts_prices(self._session, self._user_agent, zone, first, last)
                result += [price for price in other if any(begin <= price[0] < until for begin, until in gaps)]
        except ElectricityPricesApiClientError as error:
            asked_for = timedelta()
            if isinstance(error, ElectricityPricesApiClientRateLimitError) and error.retry_after:
                asked_for = timedelta(seconds=error.retry_after)
            self._reserve_failed = (self._now(), asked_for)
            _LOGGER.info("Energy-Charts cannot stand in: %s", error)
        return result


def _touches_today(zone: ElectricityPricesZone, gaps: list[tuple[datetime, datetime]], now: datetime) -> bool:
    """Return whether one of the gaps reaches into today."""
    local = ZoneInfo(zone.timezone)
    today = now.astimezone(local).date()
    first = datetime.combine(today, time(), local)
    last = datetime.combine(today + timedelta(days=1), time(), local)
    return any(begin < last and until > first for begin, until in gaps)


def _due(moment: datetime) -> datetime:
    """Return from when the price of a moment can be expected: after the auction of the day before."""
    day = moment.astimezone(MARKET_TIMEZONE).date() - timedelta(days=1)
    return datetime.combine(day, PUBLISHED_AT, MARKET_TIMEZONE)


def _find_gaps(
    zone: ElectricityPricesZone, start: datetime, end: datetime, prices: list[SpotPrice], now: datetime
) -> list[tuple[datetime, datetime]]:
    """
    Return the parts of the range without a price that should have one.

    Every day up to today should be complete, and tomorrow once a part of it is there or it is overdue.
    """
    local = ZoneInfo(zone.timezone)
    today = now.astimezone(local).date()
    overdue = now.astimezone(MARKET_TIMEZONE).time() >= OVERDUE_AT
    day = start.astimezone(local).date()
    gaps: list[tuple[datetime, datetime]] = []
    while day <= min((end - timedelta(microseconds=1)).astimezone(local).date(), today + timedelta(days=1)):
        # In UTC, as differences between local times count the hours of the clock, also the one it skips
        first = max(start, datetime.combine(day, time(), local).astimezone(UTC))
        last = min(end, datetime.combine(day + timedelta(days=1), time(), local).astimezone(UTC))
        there = sorted(price for price in prices if price[1] > first and price[0] < last)
        if day <= today or there or overdue:
            reached = first
            for begin, until, _ in there:
                if begin - reached >= QUARTER_HOUR:
                    gaps.append((reached, begin))
                reached = max(reached, until)
            if last - reached >= QUARTER_HOUR:
                gaps.append((reached, last))
        day += timedelta(days=1)
    return gaps


def _join_near(gaps: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """Return the ranges to ask for: gaps less than a week apart share a request."""
    ranges = [gaps[0]]
    for first, last in gaps[1:]:
        if first - ranges[-1][1] < timedelta(days=7):
            ranges[-1] = (ranges[-1][0], last)
        else:
            ranges.append((first, last))
    return ranges
