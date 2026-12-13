"""
API package for electricity_prices.

Exception hierarchy:
    ElectricityPricesApiClientError (base)
    ├── ElectricityPricesApiClientCommunicationError (network/timeout)
    │   └── ElectricityPricesApiClientRateLimitError (429, carries retry_after)
    └── ElectricityPricesApiClientAuthenticationError (401/403)

The coordinator maps them onto ConfigEntryAuthFailed and UpdateFailed; nothing else
in the integration imports this package.
"""

from .client import (
    FAN_SPEEDS,
    ElectricityPricesApiClient,
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
)

__all__ = [
    "FAN_SPEEDS",
    "ElectricityPricesApiClient",
    "ElectricityPricesApiClientAuthenticationError",
    "ElectricityPricesApiClientCommunicationError",
    "ElectricityPricesApiClientError",
    "ElectricityPricesApiClientRateLimitError",
]
