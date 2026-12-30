"""
Number platform for Electricity Prices integration.

Provides configurable number entities for runtime overrides of Best Price
and Peak Price period calculation settings. These entities allow automation
of configuration parameters without using the options flow.

When enabled, these entities take precedence over the options flow settings.
When disabled (default), the options flow settings are used.
"""

from typing import TYPE_CHECKING

from homeassistant.const import Platform

from .core import ElectricityPricesConfigNumber
from .definitions import NUMBER_ENTITY_DESCRIPTIONS

if TYPE_CHECKING:
    from custom_components.electricity_prices.data import ElectricityPricesConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

PARALLEL_UPDATES = 0


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Electricity Prices number entities based on a config entry."""
    offered: set[str] = set()
    for home in entry.runtime_data.homes_and_views():
        coordinator = home.coordinator
        # Headless views expose diagnostic sensors only (see sensor/__init__.py). And these
        # settings configure the period calculation, which has no prices to work on until
        # the subscription starts - the entry reloads then.
        if coordinator.headless or not coordinator.has_price_entities:
            continue

        entities = [
            ElectricityPricesConfigNumber(coordinator, description) for description in NUMBER_ENTITY_DESCRIPTIONS
        ]
        async_add_entities(entities, config_subentry_id=home.subentry_id)
        offered |= {str(entity.unique_id) for entity in entities}

    entry.runtime_data.offered[Platform.NUMBER] = offered
