"""Exchange prices of a bidding zone in the form every price source delivers."""

from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any, override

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

from .client import async_get_energy_charts_prices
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
                    return prices
        return await async_get_smard_prices(self._session, self._user_agent, zone, start, end)
