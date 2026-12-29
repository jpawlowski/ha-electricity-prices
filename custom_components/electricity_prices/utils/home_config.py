"""The settings and identity of one home."""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import CONF_HOME, CONF_HOME_ID

from .providers import get_provider

if TYPE_CHECKING:
    from collections.abc import Mapping

    from custom_components.electricity_prices.api import ElectricityPricesProvider
    from homeassistant.config_entries import ConfigEntry


class ElectricityPricesHomeConfig:
    """
    What Home Assistant stores about one home: which one it is, how its source named it, and its settings.

    The only place that knows where these are stored. Every property reads anew, so a changed setting shows at once.
    """

    def __init__(self, entry: ConfigEntry) -> None:
        """Read the home from its config entry."""
        self._entry = entry

    @property
    def options(self) -> Mapping[str, Any]:
        """Return the settings of the home."""
        return self._entry.options

    @property
    def home_id(self) -> str:
        """Return the ID of the home at its price source, empty if the entry lacks one."""
        return self._entry.data.get(CONF_HOME_ID, "")

    @property
    def home(self) -> Mapping[str, Any]:
        """Return the home as the price source described it at setup (`ElectricityPricesHome.as_dict()`)."""
        return self._entry.data.get(CONF_HOME) or {}

    @property
    def title(self) -> str:
        """Return the title the user sees for the home."""
        return self._entry.title

    @property
    def provider(self) -> type[ElectricityPricesProvider]:
        """Return the price source of the home."""
        return get_provider(self._entry)
