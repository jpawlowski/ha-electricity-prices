"""
The forecast of wind and sun: one per country, shared by every home that wants it, whatever entry it belongs to.

It is fetched rarely and in the background, and has nothing to do with where a home gets its prices from.
"""

import asyncio
from datetime import UTC, datetime, time, timedelta
import logging
from typing import TYPE_CHECKING

from custom_components.electricity_prices.api import (
    WIND_SUN_FORECAST_ZONE,
    ElectricityPricesApiClientError,
    ElectricityPricesWindSunSource,
)
from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.logic.wind_sun import QUARTER_HOUR
from custom_components.electricity_prices.utils.user_agent import build_user_agent
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .forecast_store import MAX_AGE, ElectricityPricesStoredForecast, async_get_forecast_store

if TYPE_CHECKING:
    from custom_components.electricity_prices.logic.wind_sun import Shares
    from homeassistant.core import HomeAssistant

    from .core import ElectricityPricesDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

# The forecasts change a few times a day
REFRESH_INTERVAL = timedelta(hours=4)
RETRY_INTERVAL = timedelta(hours=1)
# When the forecast of tomorrow is expected; from then on a missing one is asked for more often
TOMORROW_EXPECTED_AT = time(18)
# How often a home looks whether something is due, which costs no request. Not tied to the updates of the prices,
# which stop for good when their source rejects the credentials
CHECK_INTERVAL = timedelta(minutes=5)


class ElectricityPricesWindSunForecast:
    """The forecast of one country, until the end of tomorrow."""

    def __init__(self, hass: HomeAssistant, region: str, source: ElectricityPricesWindSunSource) -> None:
        """Start without a forecast."""
        self._hass = hass
        self._region = region
        self._source = source
        self._shares: Shares = []
        self._fetch: asyncio.Task[None] | None = None
        self._next_attempt: datetime | None = None
        self._restored = False
        self.fetched_at: datetime | None = None

    @property
    def shares(self) -> Shares:
        """Return the quarter hours from the running one until the end of tomorrow, none if too old."""
        now = dt_util.utcnow()
        if self.fetched_at is None or now - self.fetched_at > MAX_AGE:
            return []
        end = _start_of_day(now, 2)
        return [(start, share) for start, share in self._shares if now - QUARTER_HOUR < start < end]

    @property
    def due(self) -> bool:
        """Return whether it is time to ask again."""
        return self._next_attempt is None or dt_util.utcnow() >= self._next_attempt

    async def async_refresh(self) -> None:
        """
        Ask for the forecast if that is due. Who asks while another does, waits for the same answer.

        The fetch belongs to no config entry: unloading one must not cancel what the homes of others wait for.
        """
        if self._fetch is None or self._fetch.done():
            if not self.due:
                return
            self._fetch = self._hass.async_create_background_task(
                self._async_fetch(), "electricity_prices_wind_sun", eager_start=False
            )
        await asyncio.shield(self._fetch)

    async def _async_fetch(self) -> None:
        store, key = async_get_forecast_store(self._hass), f"wind_sun|{self._region}"
        if not self._restored:
            stored = await store.async_get(key)
            self._restored = True
            if stored is not None:
                self._shares, self.fetched_at = stored.values, stored.fetched_at
                self._next_attempt = self._plan_next(stored.fetched_at)
                if not self.due:
                    return
        now = dt_util.utcnow()
        before = self._next_attempt
        # Set before asking, so that no failure, also one nobody foresaw, is followed by another request at once
        self._next_attempt = now + RETRY_INTERVAL
        end = _start_of_day(now, 2)
        try:
            shares = await self._source.async_get_shares(
                self._region, _start_of_day(now, 0), end, refresh_after=REFRESH_INTERVAL
            )
        except asyncio.CancelledError:
            # Home Assistant stops. Nothing was answered, so this was no attempt
            self._next_attempt = before
            raise
        except ElectricityPricesApiClientError as error:
            _LOGGER.info("No forecast of wind and sun this time: %s", error)
            return
        self._shares = shares
        self.fetched_at = dt_util.utcnow()
        self._next_attempt = self._plan_next(now)
        await store.async_set(key, ElectricityPricesStoredForecast(fetched_at=self.fetched_at, values=shares))

    def _plan_next(self, asked_at: datetime) -> datetime:
        """Return when to ask again after the forecast there is, which came at that moment."""
        next_attempt = asked_at + REFRESH_INTERVAL
        if self._shares and self._shares[-1][0] >= _start_of_day(asked_at, 2) - QUARTER_HOUR:
            return next_attempt
        day = asked_at.astimezone(WIND_SUN_FORECAST_ZONE).date()
        expected = datetime.combine(day, TOMORROW_EXPECTED_AT, WIND_SUN_FORECAST_ZONE).astimezone(UTC)
        expected += self._source.jitter
        return min(next_attempt, expected) if asked_at < expected else asked_at + RETRY_INTERVAL


def _start_of_day(now: datetime, days: int) -> datetime:
    """Return the start of today or of a day after it, where the forecasts are made."""
    day = now.astimezone(WIND_SUN_FORECAST_ZONE).date() + timedelta(days=days)
    return datetime.combine(day, time(), WIND_SUN_FORECAST_ZONE).astimezone(UTC)


DATA_WIND_SUN: HassKey[dict[str, ElectricityPricesWindSunForecast]] = HassKey(f"{DOMAIN}_wind_sun")
DATA_WIND_SUN_SOURCE: HassKey[ElectricityPricesWindSunSource] = HassKey(f"{DOMAIN}_wind_sun_source")


class ElectricityPricesWindSunManager:
    """What one home has to do with the forecast of its country."""

    def __init__(self, coordinator: ElectricityPricesDataUpdateCoordinator) -> None:
        """Start without a task."""
        self._coordinator = coordinator
        self._task: asyncio.Task[None] | None = None
        self._seen: datetime | None = None

    @property
    def forecast(self) -> ElectricityPricesWindSunForecast | None:
        """Return the forecast for the home, or None if it wants or gets none."""
        coordinator = self._coordinator
        home_config = coordinator.home_config
        region = home_config.wind_sun_region(coordinator.hass.config.country)
        if region is None or not home_config.wind_sun_enabled:
            return None
        forecasts = coordinator.hass.data.setdefault(DATA_WIND_SUN, {})
        if region not in forecasts:
            forecasts[region] = ElectricityPricesWindSunForecast(coordinator.hass, region, self._source())
        return forecasts[region]

    def _source(self) -> ElectricityPricesWindSunSource:
        """Return the one source for every country, so that they share what it remembers of failed requests."""
        coordinator = self._coordinator
        if DATA_WIND_SUN_SOURCE not in coordinator.hass.data:
            coordinator.hass.data[DATA_WIND_SUN_SOURCE] = ElectricityPricesWindSunSource(
                async_get_clientsession(coordinator.hass),
                build_user_agent(coordinator.config_entry.runtime_data.integration),
                dt_util.utcnow,
            )
        return coordinator.hass.data[DATA_WIND_SUN_SOURCE]

    @callback
    def async_start(self) -> None:
        """Fetch what is due now and from now on, until the entry unloads."""
        if self.forecast is None:
            return
        coordinator = self._coordinator

        @callback
        def check(_now: datetime) -> None:
            self.request_refresh()

        coordinator.config_entry.async_on_unload(async_track_time_interval(coordinator.hass, check, CHECK_INTERVAL))
        self.request_refresh()

    def request_refresh(self) -> None:
        """Fetch in the background if due, and tell the entities of the home about news. Never waits, never fails."""
        if (forecast := self.forecast) is None or (self._task is not None and not self._task.done()):
            return
        if not forecast.due and forecast.fetched_at == self._seen:
            return
        coordinator = self._coordinator
        self._task = coordinator.config_entry.async_create_background_task(
            coordinator.hass, self._async_refresh(forecast), "electricity_prices_wind_sun", eager_start=False
        )

    async def _async_refresh(self, forecast: ElectricityPricesWindSunForecast) -> None:
        await forecast.async_refresh()
        self._seen = forecast.fetched_at
        self._coordinator.async_update_listeners()
