"""
Custom integration to integrate electricity_prices with Home Assistant.

For more details about this integration, please refer to:
https://github.com/jpawlowski/ha-electricity-prices
"""

from typing import TYPE_CHECKING

from homeassistant.const import Platform
import homeassistant.helpers.config_validation as cv

from .const import DOMAIN, SUBENTRY_TYPE_HOME
from .coordinator import ElectricityPricesDataUpdateCoordinator
from .coordinator.price_store import ElectricityPricesPriceStore
from .data import ElectricityPricesData
from .utils.providers import create_provider

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .data import ElectricityPricesConfigEntry

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
) -> None:
    """Set up a connection to a price source: fetch the prices of every channel, then forward the platforms."""
    provider = create_provider(hass, entry.data)
    store = ElectricityPricesPriceStore(hass, entry.entry_id)
    await store.async_load(entry.subentries)
    coordinators = {
        subentry.subentry_id: ElectricityPricesDataUpdateCoordinator(hass, entry, subentry, provider, store)
        for subentry in entry.get_subentries_of_type(SUBENTRY_TYPE_HOME)
    }
    for coordinator in coordinators.values():
        await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = ElectricityPricesData(provider=provider, coordinators=coordinators)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    for coordinator in coordinators.values():
        entry.async_on_unload(coordinator.async_start_clock())
    entry.async_on_unload(entry.add_update_listener(_async_entry_updated))


async def async_unload_entry(
    hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
) -> None:
    """Unload a config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ElectricityPricesConfigEntry) -> None:
    """Delete the stored prices of a removed config entry."""
    await ElectricityPricesPriceStore(hass, entry.entry_id).async_remove()


async def _async_entry_updated(hass: HomeAssistant, entry: ElectricityPricesConfigEntry) -> None:
    """Reload after a change; Home Assistant does not do it when a subentry is added or removed."""
    hass.config_entries.async_schedule_reload(entry.entry_id)
