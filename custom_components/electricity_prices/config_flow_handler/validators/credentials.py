"""API token check against Tibber and the errors it raises."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClient,
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientUnreachableError,
)
from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.utils.user_agent import build_user_agent
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util


class ElectricityPricesInvalidAuthError(HomeAssistantError):
    """Error to indicate invalid authentication."""


class ElectricityPricesCannotConnectError(HomeAssistantError):
    """Error to indicate that Tibber did not answer at all."""


class ElectricityPricesServiceError(HomeAssistantError):
    """Error to indicate that Tibber answered the token check with an error."""


class ElectricityPricesRateLimitedError(HomeAssistantError):
    """Error to indicate that Tibber rate-limited the token check."""


async def validate_api_token(hass: HomeAssistant, token: str) -> dict:
    """
    Validate Tibber API token.

    Args:
        hass: Home Assistant instance
        token: Tibber API access token

    Returns:
        dict with viewer data on success

    Raises:
        ElectricityPricesInvalidAuthError: Invalid token
        ElectricityPricesRateLimitedError: Tibber rate-limited the request
        ElectricityPricesCannotConnectError: Tibber did not answer
        ElectricityPricesServiceError: Tibber answered with an error

    """
    try:
        integration = await async_get_integration(hass, DOMAIN)
        client = ElectricityPricesApiClient(
            access_token=token,
            session=async_create_clientsession(hass),
            user_agent=build_user_agent(integration),
            now=dt_util.now,
        )
        result = await client.async_get_viewer_details()
        return result["viewer"]
    except ElectricityPricesApiClientAuthenticationError as exception:
        raise ElectricityPricesInvalidAuthError from exception
    except ElectricityPricesApiClientRateLimitError as exception:
        raise ElectricityPricesRateLimitedError from exception
    except ElectricityPricesApiClientUnreachableError as exception:
        raise ElectricityPricesCannotConnectError from exception
    except ElectricityPricesApiClientError as exception:
        raise ElectricityPricesServiceError(str(exception)) from exception
