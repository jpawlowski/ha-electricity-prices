"""The currency a home is billed in."""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import get_default_currency_for_country
from homeassistant.config_entries import ConfigEntryState

if TYPE_CHECKING:
    from custom_components.electricity_prices.data import ElectricityPricesConfigEntry

    from .home_config import ElectricityPricesHomeConfig


def get_home_currency(entry: ElectricityPricesConfigEntry, home_config: ElectricityPricesHomeConfig) -> str:
    """
    Return the currency of a home.

    The prices of a loaded home carry it. Before that, the home stored at setup does, and otherwise the currency
    electricity is billed in in the home's country.
    """
    if entry.state is ConfigEntryState.LOADED and (loaded := entry.runtime_data.homes.get(home_config.subentry_id)):
        if currency := (loaded.coordinator.data or {}).get("currency"):
            return currency
    home = home_config.home
    return home.get("currency") or get_default_currency_for_country(home.get("country"))
