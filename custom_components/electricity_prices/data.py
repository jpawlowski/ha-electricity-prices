"""Custom types for electricity_prices."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.loader import Integration

    from .api import ElectricityPricesProvider
    from .coordinator import ElectricityPricesDataUpdateCoordinator
    from .coordinator.interval_pool import ElectricityPricesIntervalPool


@dataclass
class ElectricityPricesHomeData:
    """
    What runs for a home, or for a time-travel view of one: a coordinator on its own clock, with its own pool.

    `coordinator.view` tells the two apart. It is None for a home, also once the home is a subentry itself.
    """

    coordinator: ElectricityPricesDataUpdateCoordinator
    interval_pool: ElectricityPricesIntervalPool
    # Its subentry, which its devices and entities belong to; None while the home is the config entry
    subentry_id: str | None = None
    # Copy of the view's data as it was at setup. Home Assistant mutates ConfigSubentry
    # in place on reconfigure, so its data already shows the new values by the time the
    # update listener runs - comparing against it would never detect a change.
    config: dict[str, Any] = field(default_factory=dict)


@dataclass
class ElectricityPricesData:
    """Data for the electricity_prices integration."""

    provider: ElectricityPricesProvider
    integration: Integration
    homes: dict[str, ElectricityPricesHomeData]
    """The homes by their subentry ID, or by the entry ID while the home is the config entry."""
    views: dict[str, ElectricityPricesHomeData] = field(default_factory=dict)
    """The time-travel views of all homes by their subentry ID (see time_travel.py)."""

    @property
    def home(self) -> ElectricityPricesHomeData:
        """Return the only home."""
        [home] = self.homes.values()
        return home

    def homes_and_views(self) -> list[ElectricityPricesHomeData]:
        """Return everything that runs, homes first: the device of a view links to that of its home."""
        return [*self.homes.values(), *self.views.values()]


if TYPE_CHECKING:
    type ElectricityPricesConfigEntry = ConfigEntry[ElectricityPricesData]
