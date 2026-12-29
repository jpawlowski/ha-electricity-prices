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
from custom_components.electricity_prices.utils.providers import unavailable_home_details
from homeassistant.const import EntityCategory

from .core import ElectricityPricesSensor
from .definitions import ENTITY_DESCRIPTIONS, PRICE_DEPENDENT_DIAGNOSTIC_KEYS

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
    """Set up Electricity Prices sensor based on a config entry."""
    coordinator = entry.runtime_data.coordinator

    # Get display mode from config
    display_mode = entry.runtime_data.coordinator.home_config.options.get(CONF_CURRENCY_DISPLAY_MODE, DISPLAY_MODE_BASE)

    unavailable = unavailable_home_details(entry)

    # Filter entity descriptions based on display mode
    # Skip current_interval_price_base if user configured major display
    # (regular current_interval_price already shows major units)
    entities_to_create = [
        entity_description
        for entity_description in ENTITY_DESCRIPTIONS
        if not (entity_description.key == "current_interval_price_base" and display_mode == DISPLAY_MODE_BASE)
        and entity_description.key not in unavailable
    ]

    # While the subscription has not started there are no prices: only the sensors
    # that need none exist, the rest is created when the entry reloads at the start.
    live_descriptions = (
        entities_to_create
        if coordinator.has_price_entities
        else [
            entity_description
            for entity_description in entities_to_create
            if entity_description.entity_category == EntityCategory.DIAGNOSTIC
            and entity_description.key not in PRICE_DEPENDENT_DIAGNOSTIC_KEYS
        ]
    )

    async_add_entities(
        ElectricityPricesSensor(
            coordinator=coordinator,
            entity_description=entity_description,
        )
        for entity_description in live_descriptions
    )

    # One set of sensors per time-travel view, each on its own coordinator and
    # its own device. config_subentry_id is what files that device under the
    # subentry instead of the config entry.
    for subentry_id, view in entry.runtime_data.subentries.items():
        # A headless view keeps its diagnostic sensors - they are what makes its
        # configuration visible - but drops the price sensors. Its data is still
        # fetched and stays reachable through the services.
        view_descriptions = (
            [
                entity_description
                for entity_description in entities_to_create
                if entity_description.entity_category == EntityCategory.DIAGNOSTIC
            ]
            if view.coordinator.headless
            else entities_to_create
        )

        async_add_entities(
            (
                ElectricityPricesSensor(
                    coordinator=view.coordinator,
                    entity_description=entity_description,
                    subentry=view.subentry,
                )
                for entity_description in view_descriptions
            ),
            config_subentry_id=subentry_id,
        )
