"""Sensor platform for electricity_prices."""

from typing import TYPE_CHECKING

from .entity import ElectricityPricesSensor
from .interval_price import ENTITY_DESCRIPTIONS as INTERVAL_PRICE_DESCRIPTIONS

# Read-only platform: the coordinator already serializes the fetch.
PARALLEL_UPDATES = 0

if TYPE_CHECKING:
    from custom_components.electricity_prices.data import ElectricityPricesConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

ENTITY_DESCRIPTIONS = (*INTERVAL_PRICE_DESCRIPTIONS,)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors of every price channel."""
    for subentry_id, coordinator in entry.runtime_data.coordinators.items():
        async_add_entities(
            (ElectricityPricesSensor(coordinator, description) for description in ENTITY_DESCRIPTIONS),
            config_subentry_id=subentry_id,
        )
