"""Keep the fetched prices across restarts."""

from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.logic.interval import ElectricityPricesInterval
from homeassistant.helpers.storage import Store

if TYPE_CHECKING:
    from collections.abc import Collection

    from homeassistant.core import HomeAssistant

STORAGE_VERSION = 1


class ElectricityPricesPriceStore:
    """The prices of every channel of one config entry, in one file but separate from each other."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Set up the store of a config entry."""
        self._store: Store[dict[str, list[dict[str, Any]]]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")
        self._channels: dict[str, list[dict[str, Any]]] = {}

    async def async_load(self, subentry_ids: Collection[str]) -> None:
        """Read the file and drop the channels that no longer exist."""
        stored = await self._store.async_load() or {}
        self._channels = {key: prices for key, prices in stored.items() if key in subentry_ids}
        if len(self._channels) < len(stored):
            await self._store.async_save(self._channels)

    def get(self, subentry_id: str) -> list[ElectricityPricesInterval]:
        """Return the stored prices of a channel."""
        return [
            ElectricityPricesInterval(
                **{
                    **price,
                    "start": datetime.fromisoformat(price["start"]),
                    "end": datetime.fromisoformat(price["end"]),
                }
            )
            for price in self._channels.get(subentry_id, [])
        ]

    async def async_set(self, subentry_id: str, intervals: Collection[ElectricityPricesInterval]) -> None:
        """Replace the stored prices of a channel."""
        self._channels[subentry_id] = [
            {**asdict(interval), "start": interval.start.isoformat(), "end": interval.end.isoformat()}
            for interval in intervals
        ]
        await self._store.async_save(self._channels)

    async def async_remove(self) -> None:
        """Delete the file."""
        await self._store.async_remove()
