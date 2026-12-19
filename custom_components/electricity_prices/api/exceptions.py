"""Exceptions every price source raises, whatever its API calls them."""


class ElectricityPricesApiClientError(Exception):
    """Exception to indicate a general API error, such as an invalid argument."""

    UNKNOWN_ERROR = "Unknown GraphQL error"
    MALFORMED_ERROR = "Malformed GraphQL error: {error}"
    GRAPHQL_ERROR = "GraphQL error: {message}"
    EMPTY_DATA_ERROR = "Empty data received for {query_type}"
    INVALID_QUERY_ERROR = "Invalid GraphQL query: {message}"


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

    INVALID_CREDENTIALS = "Invalid access token or expired credentials"


class ElectricityPricesApiClientPermissionError(ElectricityPricesApiClientTransientError):
    """Exception to indicate insufficient permissions."""

    INSUFFICIENT_PERMISSIONS = "Access forbidden - insufficient permissions for this operation"
