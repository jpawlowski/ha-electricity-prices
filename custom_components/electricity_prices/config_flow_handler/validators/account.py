"""Read the account behind a set of credentials, for every flow that needs it."""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
)
from custom_components.electricity_prices.const import LOGGER

if TYPE_CHECKING:
    from custom_components.electricity_prices.api import ElectricityPricesAccount, ElectricityPricesProvider


async def async_read_account(
    provider: ElectricityPricesProvider,
) -> tuple[ElectricityPricesAccount | None, str | None]:
    """
    Read the account from the price source.

    Returns:
        The account and no error, or None and the translation key of the error.

    """
    try:
        return await provider.async_get_account(), None
    except ElectricityPricesApiClientAuthenticationError:
        return None, "invalid_auth"
    except ElectricityPricesApiClientRateLimitError:
        return None, "rate_limited"
    except ElectricityPricesApiClientCommunicationError:
        return None, "cannot_connect"
    except ElectricityPricesApiClientError as exception:
        LOGGER.debug("%s answered the account query with an error: %s", provider.name, exception)
        return None, "service_error"
    except Exception:  # noqa: BLE001 - Anything unexpected still has to reach the form.
        LOGGER.exception("Unexpected exception")
        return None, "unknown"
