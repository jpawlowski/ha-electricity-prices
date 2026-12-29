"""Exceptions every price source raises, whatever its API calls them."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .interval import ElectricityPricesInterval


class ElectricityPricesApiClientError(Exception):
    """
    Exception to indicate a general API error, such as an invalid argument.

    Attributes:
        delivered: The prices of the request that did arrive, where the source answered but lacks a part because of
            this error. None where it answered nothing. Whoever fetches keeps them and raises the error on, so that
            nothing is asked for twice and the caller still learns that something is missing.

    """

    delivered: list[ElectricityPricesInterval] | None = None


class ElectricityPricesApiClientTransientError(ElectricityPricesApiClientError):
    """
    Exception for a failure that cached data can bridge: network trouble, rate limits, 403, server errors.

    A query the source rejects (HTTP 400, VALIDATION_ERROR) counts too, so the sensors keep serving
    cached prices instead of failing. Code that falls back to cached data catches this class, never the base: an
    authentication error must reach the coordinator to start reauth.
    """


class ElectricityPricesApiClientCommunicationError(ElectricityPricesApiClientTransientError):
    """Exception to indicate a communication error."""

    TIMEOUT_ERROR = "Timeout error fetching information - {exception}"
    CONNECTION_ERROR = "Error fetching information - {exception}"


class ElectricityPricesApiClientUnreachableError(ElectricityPricesApiClientCommunicationError):
    """Exception to indicate that the source did not answer at all: timeout, connection or DNS failure."""


class ElectricityPricesApiClientRateLimitError(ElectricityPricesApiClientCommunicationError):
    """Exception to indicate that the source rate-limited the request."""

    RATE_LIMIT_ERROR = "Rate limit exceeded. Please wait {retry_after} seconds before retrying"

    def __init__(self, retry_after: int | None = None) -> None:
        """Store the seconds the source asked to wait, or None when it did not say."""
        super().__init__(
            self.RATE_LIMIT_ERROR.format(retry_after=retry_after if retry_after is not None else "unknown")
        )
        self.retry_after = retry_after


class ElectricityPricesApiClientAuthenticationError(ElectricityPricesApiClientError):
    """Exception to indicate an authentication error."""


class ElectricityPricesApiClientPermissionError(ElectricityPricesApiClientTransientError):
    """Exception to indicate insufficient permissions."""

    INSUFFICIENT_PERMISSIONS = "Access forbidden - insufficient permissions for this operation"


def with_delivered[_E: ElectricityPricesApiClientError](
    error: _E, delivered: list[ElectricityPricesInterval] | None
) -> _E:
    """Return a copy of an error that carries what arrived; the original may be kept and raised again."""
    # Not copy(): it calls the class with the message, which a rate limit takes for the seconds to wait
    result = type(error).__new__(type(error))
    result.__dict__.update(error.__dict__)
    result.args = error.args
    result.delivered = delivered
    return result
