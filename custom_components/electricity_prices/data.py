"""Custom types for electricity_prices."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from datetime import datetime

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.loader import Integration

    from .api import ElectricityPricesAccount, ElectricityPricesPriceSource, ElectricityPricesProvider
    from .coordinator import ElectricityPricesDataUpdateCoordinator
    from .coordinator.battery import ElectricityPricesBatteryCoordinator
    from .coordinator.interval_pool import ElectricityPricesIntervalPool


@dataclass
class ElectricityPricesHomeData:
    """
    What runs for a home, or for a time-travel view of one: a coordinator on its own clock, with its own pool.

    `coordinator.view` tells the two apart: it is None for a home.
    """

    coordinator: ElectricityPricesDataUpdateCoordinator
    interval_pool: ElectricityPricesIntervalPool
    # Its subentry, which its devices and entities belong to
    subentry_id: str
    # What a reload has to follow when it changes, as it was at setup (see _home_setup_config in __init__.py).
    # Home Assistant mutates ConfigSubentry in place, so comparing against it would never detect a change.
    config: dict[str, Any] = field(default_factory=dict)


@dataclass
class ElectricityPricesData:
    """Data for the electricity_prices integration."""

    provider: ElectricityPricesProvider
    price_source: ElectricityPricesPriceSource
    """What the pools and coordinators ask: the provider, shared between them for a source with price zones."""
    integration: Integration
    homes: dict[str, ElectricityPricesHomeData]
    """The homes by their subentry ID."""
    views: dict[str, ElectricityPricesHomeData] = field(default_factory=dict)
    """The time-travel views of all homes by their subentry ID (see time_travel.py)."""
    batteries: dict[str, ElectricityPricesBatteryCoordinator] = field(default_factory=dict)
    """The batteries by their subentry ID."""
    battery_configs: dict[str, dict[str, Any]] = field(default_factory=dict)
    """What a reload has to follow of each battery, as it was at setup."""
    asked_account: tuple[datetime, ElectricityPricesAccount] | None = None
    """What the source last said about the account when another entry wanted to move a home here, and when."""
    asked_account_at: datetime | None = None
    """When it was last asked for that, whether or not it answered."""
    asked_account_error: str | None = None
    """Why it did not answer then, or None."""

    offered: dict[str, set[str]] = field(default_factory=dict)
    """
    The unique IDs each platform handed over to Home Assistant, written as the last thing of its setup.

    Home Assistant only logs a platform that fails, so one that is not in here did not get to its end.
    """

    def homes_and_views(self) -> list[ElectricityPricesHomeData]:
        """Return everything that runs, homes first: the device of a view links to that of its home."""
        return [*self.homes.values(), *self.views.values()]


if TYPE_CHECKING:
    type ElectricityPricesConfigEntry = ConfigEntry[ElectricityPricesData]
