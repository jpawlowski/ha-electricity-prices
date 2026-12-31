"""
Sensor platform for Electricity Prices integration.

Provides electricity price sensors organized by calculation method:
- Interval-based: Current/next/previous price intervals
- Rolling hour: 5-interval sliding windows (2h 30m periods)
- Daily statistics: Min/max/avg within calendar day boundaries
- 24h windows: Trailing/leading statistics from current interval
- Future forecast: N-hour price predictions
- Volatility: Price variation analysis
- Diagnostic: System information and metadata

See definitions.py for complete sensor catalog.
"""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import CONF_CURRENCY_DISPLAY_MODE, DISPLAY_MODE_BASE
from custom_components.electricity_prices.entity_utils.feed_in import unavailable_feed_in_keys
from custom_components.electricity_prices.entity_utils.forecast import (
    unavailable_forecast_keys,
    unavailable_wind_sun_keys,
)
from custom_components.electricity_prices.utils.providers import unavailable_home_details
from homeassistant.const import EntityCategory, Platform

from .battery import BATTERY_SENSORS, ElectricityPricesBatterySensor
from .core import ElectricityPricesSensor
from .definitions import (
    ENTITY_DESCRIPTIONS,
    FEED_IN_SENSOR_KEYS,
    FORECAST_SENSOR_KEYS,
    PRICE_DEPENDENT_DIAGNOSTIC_KEYS,
    WIND_SUN_SENSOR_KEYS,
)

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
    """Set up Electricity Prices sensor based on a config entry."""
    unavailable = unavailable_home_details(entry)

    offered: set[str] = set()
    for home in entry.runtime_data.homes_and_views():
        coordinator = home.coordinator
        display_mode = coordinator.home_config.options.get(CONF_CURRENCY_DISPLAY_MODE, DISPLAY_MODE_BASE)

        no_feed_in = unavailable_feed_in_keys(hass, coordinator, Platform.SENSOR, FEED_IN_SENSOR_KEYS)

        no_forecast = unavailable_forecast_keys(hass, coordinator, Platform.SENSOR, FORECAST_SENSOR_KEYS)

        no_wind_sun = unavailable_wind_sun_keys(hass, coordinator, Platform.SENSOR, WIND_SUN_SENSOR_KEYS)

        # current_interval_price already shows major units if the user configured them
        descriptions = [
            description
            for description in ENTITY_DESCRIPTIONS
            if not (
                description.key in ("current_interval_price_base", "feed_in_price_base")
                and display_mode == DISPLAY_MODE_BASE
            )
            and description.key not in unavailable | no_feed_in | no_forecast | no_wind_sun
        ]
        if coordinator.headless:
            # A headless view keeps its diagnostic sensors - they are what makes its
            # configuration visible - but drops the price sensors. Its data is still
            # fetched and stays reachable through the services.
            descriptions = [item for item in descriptions if item.entity_category == EntityCategory.DIAGNOSTIC]
        elif not coordinator.has_price_entities:
            # While the subscription has not started there are no prices: only the sensors
            # that need none exist, the rest is created when the entry reloads at the start.
            descriptions = [
                item
                for item in descriptions
                if item.key in WIND_SUN_SENSOR_KEYS
                or (
                    item.entity_category == EntityCategory.DIAGNOSTIC
                    and item.key not in PRICE_DEPENDENT_DIAGNOSTIC_KEYS
                )
            ]

        entities = [ElectricityPricesSensor(coordinator, description) for description in descriptions]
        async_add_entities(entities, config_subentry_id=home.subentry_id)
        offered |= {str(entity.unique_id) for entity in entities}

    for battery in entry.runtime_data.batteries.values():
        sensors = [ElectricityPricesBatterySensor(hass, battery, description) for description in BATTERY_SENSORS]
        async_add_entities(sensors, config_subentry_id=battery.subentry_id)
        offered |= {str(sensor.unique_id) for sensor in sensors}

    entry.runtime_data.offered[Platform.SENSOR] = offered
