"""
The last answer of each forecast, kept over a restart of Home Assistant.

Apart from the published prices, in a file of its own: a forecast belongs to a place and a server, not to a home, and
none of it may end up in the interval pool.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import DOMAIN, LOGGER
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

MAX_AGE = timedelta(hours=24)
"""An older forecast says more about the weather it was made with than about what is to come."""

_STORE_VERSION = 1
_STORE_KEY = f"{DOMAIN}.forecasts"


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesStoredForecast:
    """
    One answer of a forecast.

    Attributes:
        fetched_at: When it came.
        values: Where each quarter hour starts, in UTC, and its value.
        published_until: The end of the published prices at that time, where that matters.

    """

    fetched_at: datetime
    values: list[tuple[datetime, float]]
    published_until: datetime | None = None


class ElectricityPricesForecastStore:
    """The last answer of each forecast, by a key that says what it is about."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Know nothing until something is asked for."""
        self._store: Store[dict[str, Any]] = Store(hass, _STORE_VERSION, _STORE_KEY)
        self._data: dict[str, Any] | None = None

    async def async_get(self, key: str) -> ElectricityPricesStoredForecast | None:
        """Return the last answer, or None if there is none that is young enough."""
        try:
            stored = (await self._async_load()).get(key)
            if stored is None:
                return None
            until = stored["published_until"]
            forecast = ElectricityPricesStoredForecast(
                fetched_at=datetime.fromtimestamp(stored["fetched_at"], UTC),
                values=[(datetime.fromtimestamp(start, UTC), float(value)) for start, value in stored["values"]],
                published_until=None if until is None else datetime.fromtimestamp(until, UTC),
            )
        except (KeyError, OverflowError, TypeError, ValueError) as error:
            LOGGER.warning("The stored forecast cannot be read, fetching it again: %s", type(error).__name__)
            return None
        # One from the future would count as fresh for too long after the clock was set back
        return forecast if timedelta(0) <= dt_util.utcnow() - forecast.fetched_at <= MAX_AGE else None

    async def async_set(self, key: str, forecast: ElectricityPricesStoredForecast) -> None:
        """Keep an answer, and forget those nobody can use any more."""
        data = await self._async_load()
        oldest = (dt_util.utcnow() - MAX_AGE).timestamp()
        until = forecast.published_until
        self._data = {
            other: stored for other, stored in data.items() if other != key and stored.get("fetched_at", 0) >= oldest
        } | {
            key: {
                "fetched_at": forecast.fetched_at.timestamp(),
                "published_until": None if until is None else until.timestamp(),
                "values": [[int(start.timestamp()), value] for start, value in forecast.values],
            }
        }
        try:
            await self._store.async_save(self._data)
        except (HomeAssistantError, OSError) as error:
            LOGGER.warning("The forecast cannot be stored: %s", type(error).__name__)

    async def async_remove(self) -> None:
        """Forget everything."""
        self._data = {}
        await self._store.async_remove()

    async def _async_load(self) -> dict[str, Any]:
        if self._data is None:
            try:
                stored = await self._store.async_load()
            except (HomeAssistantError, NotImplementedError, OSError) as error:
                LOGGER.warning("The stored forecasts cannot be read: %s", type(error).__name__)
                stored = None
            # Somebody else may have read it, and saved something, meanwhile
            if self._data is None:
                self._data = stored if isinstance(stored, dict) else {}
        return self._data


DATA_FORECAST_STORE: HassKey[ElectricityPricesForecastStore] = HassKey(f"{DOMAIN}_forecast_store")


def async_get_forecast_store(hass: HomeAssistant) -> ElectricityPricesForecastStore:
    """Return the one store for every home."""
    if DATA_FORECAST_STORE not in hass.data:
        hass.data[DATA_FORECAST_STORE] = ElectricityPricesForecastStore(hass)
    return hass.data[DATA_FORECAST_STORE]


async def async_forget_forecasts(hass: HomeAssistant) -> None:
    """Remove the stored forecasts, together with the last config entry."""
    await async_get_forecast_store(hass).async_remove()
