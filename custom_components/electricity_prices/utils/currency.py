"""The currency a home is billed in."""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import get_default_currency_for_country
from homeassistant.config_entries import ConfigEntryState

from .home_config import ElectricityPricesHomeConfig

if TYPE_CHECKING:
    from custom_components.electricity_prices.data import ElectricityPricesConfigEntry


def get_entry_currency(entry: ElectricityPricesConfigEntry) -> str:
    """
    Return the currency of the entry's home.

    The prices of a loaded entry carry it. Before that, the home stored at setup does, and otherwise the currency
    electricity is billed in in the home's country.
    """
    if entry.state is ConfigEntryState.LOADED and (data := entry.runtime_data.home.coordinator.data):
        if currency := data.get("currency"):
            return currency
    home = ElectricityPricesHomeConfig(entry).home
    return home.get("currency") or get_default_currency_for_country(home.get("country"))
