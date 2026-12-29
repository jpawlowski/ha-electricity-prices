"""One GET request, with every failure as one of the exceptions price sources raise."""

import logging
from typing import TYPE_CHECKING

import aiohttp

from .exceptions import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientPermissionError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientUnreachableError,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

_LOGGER = logging.getLogger(__name__)

HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
HTTP_TOO_MANY_REQUESTS = 429
HTTP_ERROR = 400

MAX_RETRY_AFTER = 24 * 60 * 60
"""The longest a server can ask to be left alone, in seconds. More is a mistake and would overflow the arithmetic."""


async def async_get(
    session: aiohttp.ClientSession,
    url: str,
    *,
    user_agent: str,
    timeout: float,
    params: Mapping[str, str] | None = None,
    token: tuple[str, str] | None = None,
    readable: int | None = None,
) -> str:
    """
    Return the body of an answer.

    Args:
        session: The HTTP session to use.
        url: The address, without the parameters.
        user_agent: What the request names itself with.
        timeout: The seconds to wait.
        params: The parameters of the address.
        token: The name and value of a further parameter that is a secret. No error shows it, and the body does not
            either, should the server repeat it.
        readable: A status that is an error, but whose body the caller wants.

    Raises:
        ElectricityPricesApiClientAuthenticationError: If it does not accept the token.
        ElectricityPricesApiClientRateLimitError: If the server asks to wait.
        ElectricityPricesApiClientPermissionError: If it refuses the request with HTTP 401 or 403.
        ElectricityPricesApiClientUnreachableError: If it does not answer.
        ElectricityPricesApiClientCommunicationError: If it answers with an error.

    """
    try:
        async with session.get(
            url,
            params={**(params or {}), **dict([token] if token else [])},
            headers={"User-Agent": user_agent},
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as response:
            if response.status == HTTP_TOO_MANY_REQUESTS:
                raise ElectricityPricesApiClientRateLimitError(_retry_after(response.headers.get("Retry-After", "")))
            if token and response.status == HTTP_UNAUTHORIZED:
                msg = f"{url} does not accept the token"
                raise ElectricityPricesApiClientAuthenticationError(msg)
            if response.status in (HTTP_UNAUTHORIZED, HTTP_FORBIDDEN) and response.status != readable:
                msg = f"{url} refused the request with HTTP {response.status}"
                raise ElectricityPricesApiClientPermissionError(msg)
            if response.status >= HTTP_ERROR and response.status != readable:
                msg = f"{url} answered with HTTP {response.status}"
                raise ElectricityPricesApiClientCommunicationError(msg)
            body = await response.text()
            return body.replace(token[1], "***") if token else body
    except UnicodeDecodeError:
        # The error holds the bytes of the whole answer
        msg = f"{url} sent an answer that is not text"
        raise ElectricityPricesApiClientCommunicationError(msg) from None
    except TimeoutError as error:
        msg = f"{url} did not answer within {timeout:g} s"
        # The original error can hold the whole address
        raise ElectricityPricesApiClientUnreachableError(msg) from (None if token else error)
    except (aiohttp.ClientError, OSError) as error:
        if token:
            # The original error can hold the whole address, so neither its text nor the error itself goes on
            msg = f"{url} could not be reached: {type(error).__name__}"
            raise ElectricityPricesApiClientUnreachableError(msg) from None
        raise ElectricityPricesApiClientUnreachableError(
            ElectricityPricesApiClientCommunicationError.CONNECTION_ERROR.format(exception=error)
        ) from error


def _retry_after(value: str) -> int | None:
    """Return the seconds of a Retry-After header, at most a day, or None without a number."""
    if not value.isdecimal():
        return None
    # Python refuses to read very long numbers at all
    return MAX_RETRY_AFTER if len(value) > len(str(MAX_RETRY_AFTER)) else min(int(value), MAX_RETRY_AFTER)
