"""
The price forecast of a home: fetched rarely and in the background, and kept apart from the published prices.

Forecast intervals only appear in `coordinator.data["priceForecast"]`. They are no part of the interval pool or of
`priceInfo`, so no level, rating or trend sees them. The periods worked out from them are in `forecastPeriods`.
Source: docs/development/decisions/20270101-periods-from-the-forecast.md
"""

from datetime import UTC, datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.api import (
    FORECAST_SOURCE,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
)
from custom_components.electricity_prices.logic.price.forecast import ElectricityPricesPriceLink, fit_price_link
from custom_components.electricity_prices.utils.user_agent import build_user_agent
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .forecast_store import MAX_AGE, ElectricityPricesStoredForecast, async_get_forecast_store
from .price_completion import complete_prices

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Mapping

    from custom_components.electricity_prices.api import ElectricityPricesForecastSource

    from .core import ElectricityPricesDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

REFRESH_INTERVAL = timedelta(hours=3)
RETRY_INTERVAL = timedelta(hours=1)

QUARTER_HOUR = timedelta(minutes=15)


def published_until(price_info: list[dict[str, Any]]) -> datetime | None:
    """Return the end of the last published interval, in UTC."""
    return _start_of(price_info[-1]) + QUARTER_HOUR if price_info else None


def _start_of(interval: Mapping[str, Any]) -> datetime:
    starts_at = interval["startsAt"]
    moment = datetime.fromisoformat(starts_at) if isinstance(starts_at, str) else starts_at
    return moment.astimezone(UTC)


def _quarter_hours(start: datetime, end: datetime) -> list[datetime]:
    """Return the start of each quarter hour between two moments."""
    return [start + QUARTER_HOUR * index for index in range(round((end - start) / QUARTER_HOUR))]


class ElectricityPricesForecastManager:
    """Fetches the forecast of one home and turns it into the prices its household would pay."""

    def __init__(self, coordinator: ElectricityPricesDataUpdateCoordinator) -> None:
        """Start without a forecast."""
        self._coordinator = coordinator
        self._server: str | None = None
        self._source: ElectricityPricesForecastSource | None = None
        # The exchange price of each quarter hour, by its start
        self._spot: list[tuple[datetime, float]] = []
        self._fetched_at: datetime | None = None
        self._next_attempt: datetime | None = None
        self._rate_limited = False
        self._published_until: datetime | None = None
        self._task: asyncio.Task[None] | None = None
        self._link_missing_logged = False

    async def async_restore(self) -> None:
        """Take up the last forecast after a restart, so that nobody has to be asked before it is due."""
        if (key := self._store_key()) is None or self._fetched_at is not None:
            return
        stored = await async_get_forecast_store(self._coordinator.hass).async_get(key)
        if stored is None or key != self._store_key():
            return
        self._spot = stored.values
        self._fetched_at = stored.fetched_at
        self._published_until = stored.published_until
        self._next_attempt = stored.fetched_at + REFRESH_INTERVAL

    def _store_key(self) -> str | None:
        """Return what the forecast of the home is stored under, or None where it has none."""
        server, zone = self._follow_settings(), self._coordinator.home_config.forecast_zone
        return None if server is None or zone is None else f"price|{zone}|{server}"

    def request_refresh(self, price_info: list[dict[str, Any]]) -> None:
        """
        Fetch a forecast in the background if one is due: every few hours, and after new prices arrived.

        Never waits and never fails, so the published prices are not held up.
        """
        if self._follow_settings() is None or (self._task is not None and not self._task.done()):
            return
        until = published_until(price_info)
        new_prices = until is not None and self._published_until is not None and until > self._published_until
        if self._next_attempt and dt_util.utcnow() < self._next_attempt and (self._rate_limited or not new_prices):
            return
        self._published_until = until
        coordinator = self._coordinator
        self._task = coordinator.config_entry.async_create_background_task(
            coordinator.hass, self._async_refresh(), "electricity_prices_price_forecast", eager_start=False
        )

    async def _async_refresh(self) -> None:
        """Ask the source, and show what it said."""
        coordinator = self._coordinator
        source, zone = self._source, coordinator.home_config.forecast_zone
        if source is None or zone is None:
            return
        # Set before asking, so that no failure, also one nobody foresaw, is followed by another request at once
        self._next_attempt = dt_util.utcnow() + RETRY_INTERVAL
        try:
            spot = await source.async_get_forecast(zone)
        except ElectricityPricesApiClientError as error:
            wait = RETRY_INTERVAL
            self._rate_limited = isinstance(error, ElectricityPricesApiClientRateLimitError)
            if isinstance(error, ElectricityPricesApiClientRateLimitError) and error.retry_after:
                wait = max(wait, timedelta(seconds=error.retry_after))
            self._next_attempt = dt_util.utcnow() + wait
            coordinator.log.for_logger(_LOGGER).info("No price forecast this time: %s", error)
        else:
            # The settings may have changed while the answer was on its way
            if source is not self._source:
                return
            self._spot = [
                (start, each.total)
                for each in spot
                for start in _quarter_hours(each.start.astimezone(UTC), each.end.astimezone(UTC))
            ]
            self._fetched_at = dt_util.utcnow()
            self._next_attempt = self._fetched_at + REFRESH_INTERVAL
            self._rate_limited = False
            if key := self._store_key():
                stored = ElectricityPricesStoredForecast(
                    fetched_at=self._fetched_at, values=self._spot, published_until=self._published_until
                )
                await async_get_forecast_store(coordinator.hass).async_set(key, stored)
        coordinator.async_publish_forecast()

    def _follow_settings(self) -> str | None:
        """Return the server of the home, and drop the forecast of another one."""
        coordinator = self._coordinator
        server = coordinator.home_config.forecast_server
        if server != self._server:
            self._server = server
            self._spot = []
            self._fetched_at = self._next_attempt = self._published_until = None
            self._rate_limited = False
            self._source = (
                None
                if server is None
                else FORECAST_SOURCE(
                    server,
                    session=async_get_clientsession(coordinator.hass),
                    user_agent=build_user_agent(coordinator.config_entry.runtime_data.integration),
                    now=dt_util.utcnow,
                )
            )
        return server

    @property
    def expired(self) -> bool:
        """Return whether there is no forecast young enough to show."""
        return self._fetched_at is None or dt_util.utcnow() - self._fetched_at > MAX_AGE

    def attach(self, data: dict[str, Any]) -> dict[str, Any]:
        """Return the data with the forecast and its periods, or without the keys where the home has the forecast off."""
        data = {key: value for key, value in data.items() if key not in ("priceForecast", "forecastPeriods")}
        if self._follow_settings() is None:
            return data
        price_info = data.get("priceInfo") or []
        forecast = self._build(price_info)
        data["priceForecast"] = forecast
        if forecast and self._fetched_at is not None:
            periods = self._coordinator.calculate_forecast_periods(price_info, forecast)
            data["forecastPeriods"] = {**periods, "valid_until": self._fetched_at + MAX_AGE}
        return data

    def _build(self, price_info: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        Return the forecast intervals after the published prices, with everything the household pays.

        The components, billing by the hour and the feed-in price count as for published prices. Levels are left
        out on purpose.
        """
        coordinator = self._coordinator
        home_config = coordinator.home_config
        until = published_until(price_info)
        now = dt_util.utcnow()
        if until is None or self.expired:
            return []
        if (link := self._price_link(price_info)) is None:
            return []
        contract = coordinator.contract
        zone = home_config.time_zone
        intervals = []
        for start, exchange in self._spot:
            if start < until or start + QUARTER_HOUR <= now or (contract and contract.end and start >= contract.end):
                continue
            moment = start.astimezone(zone)
            if (total := link.total(moment, exchange)) is None:
                # No gaps: the forecast says up to when it reaches
                break
            intervals.append(
                {"startsAt": moment, "total": total, "energy": exchange, "tax": round(total - exchange, 6)}
            )
        completed = complete_prices(
            intervals,
            [],
            home_config.price_model(self._coordinator.hass.config.country),
            zone,
            feed_in=home_config.feed_in_model,
            has_exchange_price=True,
            states_levels=True,
            hourly=home_config.bills_hourly,
        )
        return [
            {key: value for key, value in each.items() if key not in ("source", "level")} | {"forecast": True}
            for each in completed
        ]

    def _price_link(self, price_info: list[dict[str, Any]]) -> ElectricityPricesPriceLink | None:
        """Return how the price of the source follows from the exchange price, from the published intervals."""
        home_config = self._coordinator.home_config
        if not home_config.price_basis.includes:
            return ElectricityPricesPriceLink()
        zone = home_config.time_zone
        samples = []
        for interval in price_info:
            source = interval.get("source") or interval
            if source.get("energy") is not None and source.get("total") is not None:
                samples.append((_start_of(interval).astimezone(zone), source["energy"], source["total"]))
        link = fit_price_link(samples)
        if link is None and not self._link_missing_logged:
            self._link_missing_logged = True
            self._coordinator.log.for_logger(_LOGGER).info(
                "No price forecast: the known prices do not follow from the exchange price in a way to rely on"
            )
        return link
