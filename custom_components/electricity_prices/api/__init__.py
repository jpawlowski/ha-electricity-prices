"""
API package for electricity_prices: one price source per subpackage, all behind `ElectricityPricesProvider`.

Exception hierarchy:
    ElectricityPricesApiClientError (the source answered with an error)
    ├── ElectricityPricesApiClientCommunicationError (no answer)
    │   └── ElectricityPricesApiClientRateLimitError (429, carries retry_after)
    └── ElectricityPricesApiClientAuthenticationError (credentials rejected)

The coordinator maps them onto ConfigEntryAuthFailed and UpdateFailed, the config flow onto form errors.
"""

from .exceptions import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
)
from .provider import ElectricityPricesAccount, ElectricityPricesChannel, ElectricityPricesProvider
from .tibber import ElectricityPricesTibberProvider

__all__ = [
    "ElectricityPricesAccount",
    "ElectricityPricesApiClientAuthenticationError",
    "ElectricityPricesApiClientCommunicationError",
    "ElectricityPricesApiClientError",
    "ElectricityPricesApiClientRateLimitError",
    "ElectricityPricesChannel",
    "ElectricityPricesProvider",
    "ElectricityPricesTibberProvider",
]
