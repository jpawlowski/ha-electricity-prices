"""Exceptions every price source raises, whatever its API calls them."""


class ElectricityPricesApiClientError(Exception):
    """The source answered, but not with usable data."""


class ElectricityPricesApiClientCommunicationError(ElectricityPricesApiClientError):
    """The source did not answer: timeout, connection or DNS failure."""


class ElectricityPricesApiClientAuthenticationError(ElectricityPricesApiClientError):
    """The source rejected the credentials."""


class ElectricityPricesApiClientRateLimitError(ElectricityPricesApiClientCommunicationError):
    """The source asked for fewer requests."""

    def __init__(self, message: str, retry_after: float) -> None:
        """Keep the seconds the source asked to wait before the next request."""
        super().__init__(message)
        self.retry_after = retry_after
