"""The check of credentials against a price source."""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientUnreachableError,
)
from custom_components.electricity_prices.const import DOMAIN, LOGGER
from custom_components.electricity_prices.utils.providers import create_provider
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.loader import async_get_integration

if TYPE_CHECKING:
    from collections.abc import Mapping

    from custom_components.electricity_prices.api import ElectricityPricesAccount, ElectricityPricesProvider
    from homeassistant.core import HomeAssistant


async def async_check_credentials(
    hass: HomeAssistant, provider: type[ElectricityPricesProvider], credentials: Mapping[str, Any]
) -> tuple[ElectricityPricesAccount | None, str | None]:
    """
    Ask a price source for the account the credentials belong to.

    Returns:
        The account and no error, or None and the key of the form error that says why the check failed.

    """
    try:
        client = create_provider(
            provider,
            credentials,
            session=async_create_clientsession(hass),
            integration=await async_get_integration(hass, DOMAIN),
        )
        return await client.async_get_account(), None
    except ElectricityPricesApiClientAuthenticationError:
        return None, "auth"
    except ElectricityPricesApiClientRateLimitError:
        return None, "rate_limited"
    except ElectricityPricesApiClientUnreachableError:
        return None, "connection"
    except ElectricityPricesApiClientError as err:
        LOGGER.debug("%s answered the check of the credentials with an error: %s", provider.name, err)
        return None, "service_error"
    except Exception:
        LOGGER.exception("Unexpected exception")
        return None, "unknown"
