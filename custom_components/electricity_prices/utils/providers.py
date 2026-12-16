"""Create the price source a config entry is connected to."""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.api import ElectricityPricesTibberProvider
from custom_components.electricity_prices.const import CONF_PROVIDER, DOMAIN
from homeassistant.const import CONF_ACCESS_TOKEN, __version__ as HA_VERSION
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.loader import async_get_loaded_integration

if TYPE_CHECKING:
    from custom_components.electricity_prices.api import ElectricityPricesProvider
    from homeassistant.core import HomeAssistant


def create_provider(hass: HomeAssistant, data: Mapping[str, Any]) -> ElectricityPricesProvider:
    """
    Return the price source named in the entry data.

    Raises:
        ValueError: If no price source has that key.

    """
    if data[CONF_PROVIDER] == ElectricityPricesTibberProvider.key:
        version = async_get_loaded_integration(hass, DOMAIN).version
        return ElectricityPricesTibberProvider(
            session=async_get_clientsession(hass),
            access_token=data[CONF_ACCESS_TOKEN],
            user_agent=f"HomeAssistant/{HA_VERSION} {DOMAIN}/{version}",
        )
    msg = f"Unknown price source: {data[CONF_PROVIDER]}"
    raise ValueError(msg)
