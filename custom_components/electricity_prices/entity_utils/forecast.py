"""The entities of the forecasts, which only exist for a home that has them on."""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import DOMAIN
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er

from .device import entity_unique_id

if TYPE_CHECKING:
    from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
    from homeassistant.core import HomeAssistant


@callback
def unavailable_forecast_keys(
    hass: HomeAssistant, coordinator: ElectricityPricesDataUpdateCoordinator, platform: str, keys: frozenset[str]
) -> frozenset[str]:
    """
    Return the keys of the forecast entities a home does not have, and remove those left from when it had them.

    Args:
        hass: Home Assistant.
        coordinator: The coordinator of the home or of a view of it. A view shows the past and has no forecast.
        platform: The platform of the entities.
        keys: The forecast keys of that platform.

    """
    if coordinator.view is None and coordinator.home_config.forecast_server is not None:
        return frozenset()
    return _remove(hass, coordinator, platform, keys)


@callback
def unavailable_wind_sun_keys(
    hass: HomeAssistant, coordinator: ElectricityPricesDataUpdateCoordinator, platform: str, keys: frozenset[str]
) -> frozenset[str]:
    """Return the keys of the entities of wind and sun a home does not have, and remove those it had."""
    if coordinator.wind_sun is not None:
        return frozenset()
    return _remove(hass, coordinator, platform, keys)


def _remove(
    hass: HomeAssistant, coordinator: ElectricityPricesDataUpdateCoordinator, platform: str, keys: frozenset[str]
) -> frozenset[str]:
    registry = er.async_get(hass)
    for key in keys:
        unique_id = entity_unique_id(coordinator.home_config.unique_id, key, coordinator.view)
        if entity_id := registry.async_get_entity_id(platform, DOMAIN, unique_id):
            registry.async_remove(entity_id)
    return keys
