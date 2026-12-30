"""
Binary sensor platform for Electricity Prices integration.

Provides binary (on/off) sensors for price-based automation:
- Best price period detection (cheapest intervals)
- Peak price period detection (most expensive intervals)
- Price threshold indicators (below/above configured limits)
- Tomorrow data availability status

These sensors enable simple automations like "run dishwasher during
cheap periods" without complex template logic.

See definitions.py for complete binary sensor catalog.
"""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.entity_utils.feed_in import unavailable_feed_in_keys
from custom_components.electricity_prices.utils.providers import unavailable_home_details
from homeassistant.const import EntityCategory, Platform

from .core import ElectricityPricesBinarySensor
from .definitions import ENTITY_DESCRIPTIONS, FEED_IN_BINARY_SENSOR_KEYS, PRICE_DEPENDENT_DIAGNOSTIC_KEYS

if TYPE_CHECKING:
    from custom_components.electricity_prices.data import ElectricityPricesConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Electricity Prices binary sensor based on a config entry."""
    unavailable = unavailable_home_details(entry)
    available = [description for description in ENTITY_DESCRIPTIONS if description.key not in unavailable]

    offered: set[str] = set()
    for home in entry.runtime_data.homes_and_views():
        coordinator = home.coordinator
        # Headless views expose diagnostic sensors only (see sensor/__init__.py)
        if coordinator.headless:
            continue

        # Before the subscription starts there are no prices: only the diagnostic
        # binary sensors exist (see sensor/__init__.py)
        no_feed_in = unavailable_feed_in_keys(hass, coordinator, Platform.BINARY_SENSOR, FEED_IN_BINARY_SENSOR_KEYS)
        descriptions = [
            description
            for description in available
            if (coordinator.has_price_entities and description.key not in no_feed_in)
            or (
                description.entity_category == EntityCategory.DIAGNOSTIC
                and description.key not in PRICE_DEPENDENT_DIAGNOSTIC_KEYS
            )
        ]
        entities = [ElectricityPricesBinarySensor(coordinator, description) for description in descriptions]
        async_add_entities(entities, config_subentry_id=home.subentry_id)
        offered |= {str(entity.unique_id) for entity in entities}

    entry.runtime_data.offered[Platform.BINARY_SENSOR] = offered
