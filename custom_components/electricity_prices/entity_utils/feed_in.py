"""The entities of the feed-in price, which only exist for a home that feeds into the grid."""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import DOMAIN
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er

from .device import entity_unique_id

if TYPE_CHECKING:
    from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
    from homeassistant.core import HomeAssistant


@callback
def unavailable_feed_in_keys(
    hass: HomeAssistant, coordinator: ElectricityPricesDataUpdateCoordinator, platform: str, keys: frozenset[str]
) -> frozenset[str]:
    """
    Return the keys of the feed-in entities a home does not have, and remove those left from when it had them.

    Args:
        hass: Home Assistant.
        coordinator: The coordinator of the home or of a view of it.
        platform: The platform of the entities.
        keys: The feed-in keys of that platform.

    """
    if coordinator.home_config.feed_in_model is not None:
        return frozenset()
    registry = er.async_get(hass)
    for key in keys:
        unique_id = entity_unique_id(coordinator.home_config.unique_id, key, coordinator.view)
        if entity_id := registry.async_get_entity_id(platform, DOMAIN, unique_id):
            registry.async_remove(entity_id)
    return keys
