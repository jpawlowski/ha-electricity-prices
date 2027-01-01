"""The price source behind a config entry."""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.api import HOME_DETAILS, PROVIDERS
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.const import CONF_PROVIDER
from homeassistant.util import dt as dt_util

from .translations import get_custom_translation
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


def find_provider(entry: ConfigEntry) -> type[ElectricityPricesProvider] | None:
    """Return the price source of the entry, or None for a source this version does not have."""
    return PROVIDERS.get(entry.data.get(CONF_PROVIDER, ""))


def source_name(provider: type[ElectricityPricesProvider], language: str) -> str:
    """
    Return what users call a price source: a brand stays as it is, a description is translated.

    The translations of the language must be loaded.
    """
    return get_custom_translation(["sources", provider.key], language) or provider.name


def zone_name(code: str, language: str) -> str:
    """Return what a price zone is called. The translations of the language must be loaded."""
    return get_custom_translation(["zones", code], language) or ZONES[code].name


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
    Set up a price source with what it takes of the data, such as that of a config entry.

    It runs on the real clock, also for a time-travel view: "today" at the source is always the real one.
    """
    return provider(
        provider.config_from(data),
        session=session,
        user_agent=build_user_agent(integration),
        now=dt_util.now,
    )
