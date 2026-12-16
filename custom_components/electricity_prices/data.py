"""Runtime data types for electricity_prices."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

    from .api import ElectricityPricesProvider
    from .coordinator import ElectricityPricesDataUpdateCoordinator


type ElectricityPricesConfigEntry = ConfigEntry[ElectricityPricesData]


@dataclass
class ElectricityPricesData:
    """Runtime data stored on the config entry after a successful setup."""

    provider: ElectricityPricesProvider
    coordinators: dict[str, ElectricityPricesDataUpdateCoordinator]
    """One coordinator per price channel, by subentry ID."""
