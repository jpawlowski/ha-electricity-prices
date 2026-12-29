"""Exchange prices of a bidding zone in the form every price source delivers."""

from datetime import UTC, datetime, time, timedelta
import logging
from typing import TYPE_CHECKING, Any, override
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.account import ElectricityPricesAccount, ElectricityPricesHome
from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
)
from custom_components.electricity_prices.api.exchange_price import async_to_intervals
from custom_components.electricity_prices.api.exchange_rate import ElectricityPricesExchangeRates
from custom_components.electricity_prices.api.interval import ElectricityPricesInterval
from custom_components.electricity_prices.api.price_basis import ElectricityPricesPriceBasis
from custom_components.electricity_prices.api.provider import ElectricityPricesProvider
from custom_components.electricity_prices.api.source_profile import ElectricityPricesSourceProfile
from custom_components.electricity_prices.api.zones import ZONES

from .client import QUARTER_HOUR, async_get_energy_charts_prices
from .smard import async_get_smard_prices
from .zones import SMARD_IDS

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import aiohttp

    from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone, SpotPrice

_LOGGER = logging.getLogger(__name__)

# How long to leave Energy-Charts alone after it failed. It allows two requests a minute for everybody behind an address.
PAUSE_AFTER_FAILURE = timedelta(hours=1)


class ElectricityPricesEnergyChartsProvider(ElectricityPricesProvider):
    """Day-ahead prices of the electricity exchange, net and without any fee, for the zones anybody may use."""

    key = "energy_charts"
    name = "Energy-Charts"
    url = "https://www.energy-charts.info"
    offers_zones = True
    states_levels = False
    data_credit = "Energy-Charts.info, Bundesnetzagentur | SMARD.de (CC BY 4.0)"
    home_details = frozenset({"price_area_code"})
    profile = ElectricityPricesSourceProfile(zones=frozenset(SMARD_IDS))

    @override
    @classmethod
    def price_basis(cls, country: str | None) -> ElectricityPricesPriceBasis:
        """Return that the price is the bare one of the exchange."""
        return ElectricityPricesPriceBasis(has_exchange_price=True)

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
        self._rates = ElectricityPricesExchangeRates(session, user_agent)
        self._paused_until: datetime | None = None

    @override
    async def async_get_account(self) -> ElectricityPricesAccount:
        """Return the zones, which are known without asking anybody."""
        return ElectricityPricesAccount(id="public", name="", homes=tuple(ZONES[code].as_home() for code in SMARD_IDS))

    @override
    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """Return the prices between start and end, converted to the currency of the zone."""
        if start >= end:
            msg = f"Invalid time range: start ({start}) must be before end ({end})"
            raise ElectricityPricesApiClientError(msg)
        if home.id not in SMARD_IDS:
            msg = f"Unknown bidding zone: {home.id}"
            raise ElectricityPricesApiClientError(msg)
        zone = ZONES[home.id]
        return await async_to_intervals(await self._async_get_spot_prices(zone, start, end), zone, self._rates)

    async def _async_get_spot_prices(
        self, zone: ElectricityPricesZone, start: datetime, end: datetime
    ) -> list[SpotPrice]:
        """Ask Energy-Charts, and SMARD where it does not answer or has nothing for the range yet."""
        if self._paused_until is None or self._now() >= self._paused_until:
            try:
                prices = await async_get_energy_charts_prices(self._session, self._user_agent, zone, start, end)
            except ElectricityPricesApiClientError as error:
                pause = PAUSE_AFTER_FAILURE
                if isinstance(error, ElectricityPricesApiClientRateLimitError) and error.retry_after:
                    pause = timedelta(seconds=error.retry_after)
                self._paused_until = self._now() + pause
                _LOGGER.info("Energy-Charts failed, asking SMARD until %s: %s", self._paused_until, error)
            else:
                self._paused_until = None
                if prices:
                    return await self._async_fill_gaps(zone, start, end, prices)
        return await async_get_smard_prices(self._session, self._user_agent, zone, start, end)

    async def _async_fill_gaps(
        self, zone: ElectricityPricesZone, start: datetime, end: datetime, prices: list[SpotPrice]
    ) -> list[SpotPrice]:
        """
        Return the prices of Energy-Charts with what SMARD has for the quarter hours that should be there too.

        A failure of SMARD is none here, even if a caller wants nothing but the gap: what Energy-Charts delivered is
        better than nothing.
        """
        gaps = _find_gaps(zone, start, end, prices, self._now())
        if not gaps:
            return prices
        result = list(prices)
        try:
            for first, last in _join_near(gaps):
                other = await async_get_smard_prices(self._session, self._user_agent, zone, first, last)
                result += [price for price in other if any(begin <= price[0] < until for begin, until in gaps)]
        except ElectricityPricesApiClientError as error:
            _LOGGER.info("SMARD cannot fill what Energy-Charts left out: %s", error)
        return sorted(result)


def _find_gaps(
    zone: ElectricityPricesZone, start: datetime, end: datetime, prices: list[SpotPrice], now: datetime
) -> list[tuple[datetime, datetime]]:
    """
    Return the parts of the range without a price that should have one.

    Every day up to today should be complete, and tomorrow once a part of it is there; without one it is not published.
    """
    local = ZoneInfo(zone.timezone)
    today = now.astimezone(local).date()
    day = start.astimezone(local).date()
    gaps: list[tuple[datetime, datetime]] = []
    while day <= min((end - timedelta(microseconds=1)).astimezone(local).date(), today + timedelta(days=1)):
        # In UTC, as differences between local times count the hours of the clock, also the one it skips
        first = max(start.astimezone(UTC), datetime.combine(day, time(), local).astimezone(UTC))
        last = min(end.astimezone(UTC), datetime.combine(day + timedelta(days=1), time(), local).astimezone(UTC))
        there = [price for price in prices if price[1] > first and price[0] < last]
        if day <= today or there:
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
    """Return the ranges to ask SMARD for: gaps less than a week apart share its weekly files."""
    ranges = [gaps[0]]
    for first, last in gaps[1:]:
        if first - ranges[-1][1] < timedelta(days=7):
            ranges[-1] = (ranges[-1][0], last)
        else:
            ranges.append((first, last))
    return ranges
