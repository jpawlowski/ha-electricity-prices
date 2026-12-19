"""Custom types for electricity_prices."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry, ConfigSubentry
    from homeassistant.loader import Integration

    from .api import ElectricityPricesProvider
    from .coordinator import ElectricityPricesDataUpdateCoordinator
    from .coordinator.interval_pool import ElectricityPricesIntervalPool


@dataclass
class ElectricityPricesSubentryData:
    """Runtime data of a single time-travel subentry."""

    subentry: ConfigSubentry
    coordinator: ElectricityPricesDataUpdateCoordinator
    interval_pool: ElectricityPricesIntervalPool
    # Copy of subentry.data as it was when this view was set up. Home Assistant
    # mutates ConfigSubentry in place on reconfigure, so `subentry.data` already
    # shows the new values by the time the update listener runs - comparing
    # against it would never detect a change.
    config: dict[str, Any] = field(default_factory=dict)


@dataclass
class ElectricityPricesData:
    """Data for the electricity_prices integration."""

    provider: ElectricityPricesProvider
    coordinator: ElectricityPricesDataUpdateCoordinator
    integration: Integration
    interval_pool: ElectricityPricesIntervalPool  # Shared interval pool per config entry
    # Time-travel views, keyed by subentry ID. Each runs its own coordinator on a
    # shifted clock with its own pool - see time_travel.py.
    subentries: dict[str, ElectricityPricesSubentryData] = field(default_factory=dict)


if TYPE_CHECKING:
    type ElectricityPricesConfigEntry = ConfigEntry[ElectricityPricesData]
