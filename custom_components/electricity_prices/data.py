"""
Runtime data types for electricity_prices.

Access pattern: entry.runtime_data.client / entry.runtime_data.coordinator
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.loader import Integration

    from .api import ElectricityPricesApiClient
    from .coordinator import ElectricityPricesDataUpdateCoordinator


type ElectricityPricesConfigEntry = ConfigEntry[ElectricityPricesData]


@dataclass
class ElectricityPricesData:
    """Runtime data stored on the config entry after a successful setup."""

    client: ElectricityPricesApiClient
    coordinator: ElectricityPricesDataUpdateCoordinator
    integration: Integration
