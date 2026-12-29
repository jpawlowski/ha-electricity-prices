"""The check of credentials against a price source."""

from datetime import timedelta
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientUnreachableError,
)
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.const import DOMAIN, LOGGER
from custom_components.electricity_prices.utils.providers import create_provider
from custom_components.electricity_prices.utils.user_agent import build_user_agent
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Mapping

    from custom_components.electricity_prices.api import (
        ElectricityPricesAccount,
        ElectricityPricesExchangeService,
        ElectricityPricesInterval,
        ElectricityPricesProvider,
    )
    from homeassistant.core import HomeAssistant


async def async_check_credentials(
    hass: HomeAssistant, provider: type[ElectricityPricesProvider], credentials: Mapping[str, Any]
) -> tuple[ElectricityPricesAccount | None, str | None]:
    """
    Ask a price source for the account the credentials belong to.

    Returns:
        The account and no error, or None and the key of the form error that says why the check failed.

    """

    async def check() -> ElectricityPricesAccount:
        client = create_provider(
            provider,
            credentials,
            session=async_create_clientsession(hass),
            integration=await async_get_integration(hass, DOMAIN),
        )
        return await client.async_get_account()

    return await _async_check(provider.name, check)


async def async_check_service(
    hass: HomeAssistant, service: type[ElectricityPricesExchangeService], credentials: Mapping[str, Any]
) -> str | None:
    """
    Ask a service of exchange prices for one price, to see whether it takes the credentials.

    Returns:
        None, or the key of the form error that says why the check failed.

    """

    async def check() -> list[ElectricityPricesInterval]:
        client = service(
            credentials,
            session=async_create_clientsession(hass),
            user_agent=build_user_agent(await async_get_integration(hass, DOMAIN)),
            now=dt_util.now,
        )
        zone = next(zone for code, zone in ZONES.items() if code in service.profile.zones)
        now = dt_util.now()
        return await client.async_get_prices(zone, now, now + timedelta(minutes=15))

    _, error = await _async_check(service.name, check)
    return error


async def _async_check[_T](name: str, check: Callable[[], Coroutine[Any, Any, _T]]) -> tuple[_T | None, str | None]:
    """Run a request that tries credentials, and name what went wrong."""
    try:
        return await check(), None
    except ElectricityPricesApiClientAuthenticationError:
        return None, "auth"
    except ElectricityPricesApiClientRateLimitError:
        return None, "rate_limited"
    except ElectricityPricesApiClientUnreachableError:
        return None, "connection"
    except ElectricityPricesApiClientError as err:
        LOGGER.debug("%s answered the check of the credentials with an error: %s", name, err)
        return None, "service_error"
    except Exception:
        LOGGER.exception("Unexpected exception")
        return None, "unknown"
