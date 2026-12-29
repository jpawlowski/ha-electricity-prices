"""One GET request, with every failure as one of the exceptions price sources raise."""

import logging
from typing import TYPE_CHECKING

import aiohttp

from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientUnreachableError,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

_LOGGER = logging.getLogger(__name__)

HTTP_TOO_MANY_REQUESTS = 429
HTTP_ERROR = 400


async def async_get(
    session: aiohttp.ClientSession,
    url: str,
    *,
    user_agent: str,
    timeout: float,
    params: Mapping[str, str] | None = None,
) -> str:
    """
    Return the body of an answer.

    Raises:
        ElectricityPricesApiClientRateLimitError: If the server asks to wait.
        ElectricityPricesApiClientUnreachableError: If it does not answer.
        ElectricityPricesApiClientCommunicationError: If it answers with an error.

    """
    try:
        async with session.get(
            url,
            params=params,
            headers={"User-Agent": user_agent},
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as response:
            if response.status == HTTP_TOO_MANY_REQUESTS:
                retry_after = response.headers.get("Retry-After", "")
                raise ElectricityPricesApiClientRateLimitError(int(retry_after) if retry_after.isdecimal() else None)
            if response.status >= HTTP_ERROR:
                msg = f"{url} answered with HTTP {response.status}"
                raise ElectricityPricesApiClientCommunicationError(msg)
            return await response.text()
    except TimeoutError as error:
        msg = f"{url} did not answer within {timeout:g} s"
        raise ElectricityPricesApiClientUnreachableError(msg) from error
    except (aiohttp.ClientError, OSError) as error:
        raise ElectricityPricesApiClientUnreachableError(
            ElectricityPricesApiClientCommunicationError.CONNECTION_ERROR.format(exception=error)
        ) from error
