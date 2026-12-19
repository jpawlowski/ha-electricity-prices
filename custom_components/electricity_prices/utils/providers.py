"""The price source behind a config entry."""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.api import HOME_DETAILS, PROVIDERS
from custom_components.electricity_prices.const import CONF_PROVIDER
from homeassistant.util import dt as dt_util

from .user_agent import build_user_agent

if TYPE_CHECKING:
    from collections.abc import Mapping

    import aiohttp

    from custom_components.electricity_prices.api import ElectricityPricesProvider
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.loader import Integration


def get_provider(entry: ConfigEntry) -> type[ElectricityPricesProvider]:
    """Return the price source the entry was set up with."""
    return PROVIDERS[entry.data[CONF_PROVIDER]]


def unavailable_home_details(entry: ConfigEntry) -> frozenset[str]:
    """Return the keys of the entities whose home detail the entry's price source never knows."""
    return HOME_DETAILS - get_provider(entry).home_details


def create_provider(
    provider: type[ElectricityPricesProvider],
    data: Mapping[str, Any],
    *,
    session: aiohttp.ClientSession,
    integration: Integration,
) -> ElectricityPricesProvider:
    """
    Set up a price source with the credentials in the data, such as that of a config entry.

    It runs on the real clock, also for a time-travel view: "today" at the source is always the real one.
    """
    return provider(
        {field.key: data[field.key] for field in provider.credentials},
        session=session,
        user_agent=build_user_agent(integration),
        now=dt_util.now,
    )
