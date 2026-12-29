"""Exchange prices of a bidding zone in the form every price source delivers."""

from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any, override
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.account import ElectricityPricesAccount, ElectricityPricesHome
from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
)
from custom_components.electricity_prices.api.interval import ElectricityPricesInterval
from custom_components.electricity_prices.api.price_basis import ElectricityPricesPriceBasis
from custom_components.electricity_prices.api.provider import ElectricityPricesProvider

from .client import SpotPrice, async_get_energy_charts_prices
from .exchange_rate import ElectricityPricesExchangeRates
from .smard import async_get_smard_prices
from .zones import ZONES, ElectricityPricesZone

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import aiohttp

_LOGGER = logging.getLogger(__name__)

# How long to leave Energy-Charts alone after it failed. It allows two requests a minute for everybody behind an address.
PAUSE_AFTER_FAILURE = timedelta(hours=1)

KWH_PER_MWH = 1000


class ElectricityPricesEnergyChartsProvider(ElectricityPricesProvider):
    """Day-ahead prices of the electricity exchange, net and without any fee, for the zones anybody may use."""

    key = "energy_charts"
    name = "Energy-Charts"
    url = "https://www.energy-charts.info"
    states_levels = False
    data_credit = "Energy-Charts.info, Bundesnetzagentur | SMARD.de (CC BY 4.0)"
    home_details = frozenset({"price_area_code"})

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
        return ElectricityPricesAccount(id="public", name="", homes=tuple(map(_home, ZONES.values())))

    @override
    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """Return the prices between start and end, converted to the currency of the zone."""
        if start >= end:
            msg = f"Invalid time range: start ({start}) must be before end ({end})"
            raise ElectricityPricesApiClientError(msg)
        zone = ZONES.get(home.id)
        if zone is None:
            msg = f"Unknown bidding zone: {home.id}"
            raise ElectricityPricesApiClientError(msg)

        spot = await self._async_get_spot_prices(zone, start, end)
        if not spot:
            return []
        local = ZoneInfo(zone.timezone)
        rates = await self._rates.async_get_rates(
            zone.currency, spot[0][0].astimezone(local).date(), spot[-1][0].astimezone(local).date()
        )
        return [
            _interval(starts_at, ends_at, price * rates[starts_at.astimezone(local).date()] / KWH_PER_MWH)
            for starts_at, ends_at, price in spot
        ]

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
                    return sorted(prices)
        return sorted(await async_get_smard_prices(self._session, self._user_agent, zone, start, end))


def _home(zone: ElectricityPricesZone) -> ElectricityPricesHome:
    """Return a zone as the home whose prices it holds."""
    return ElectricityPricesHome(
        id=zone.code,
        name=zone.name,
        timezone=zone.timezone,
        country=zone.country,
        currency=zone.currency,
        details={"price_area_code": zone.code},
    )


def _interval(starts_at: datetime, ends_at: datetime, price: float) -> ElectricityPricesInterval:
    """Return an exchange price: all of it is energy, and nothing else is known yet."""
    price = round(price, 6)
    return ElectricityPricesInterval(start=starts_at, end=ends_at, total=price, energy=price, tax=0.0)
