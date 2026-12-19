"""
Price sources: what every one of them offers, and the folder of each.

Nothing in this package imports Home Assistant or the rest of the integration. How to add a source:
docs/development/PROVIDERS.md.
"""

from .account import (
    HOME_DETAILS,
    ElectricityPricesAccount,
    ElectricityPricesContract,
    ElectricityPricesContractState,
    ElectricityPricesHome,
)
from .exceptions import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientPermissionError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesApiClientUnreachableError,
)
from .interval import ElectricityPricesInterval
from .provider import ElectricityPricesCredentialField, ElectricityPricesProvider
from .tibber import ElectricityPricesTibberProvider

PROVIDERS: dict[str, type[ElectricityPricesProvider]] = {
    provider.key: provider for provider in (ElectricityPricesTibberProvider,)
}
"""Every price source by its key, in the order the setup offers them. A new source is added here."""

__all__ = [
    "HOME_DETAILS",
    "PROVIDERS",
    "ElectricityPricesAccount",
    "ElectricityPricesApiClientAuthenticationError",
    "ElectricityPricesApiClientCommunicationError",
    "ElectricityPricesApiClientError",
    "ElectricityPricesApiClientPermissionError",
    "ElectricityPricesApiClientRateLimitError",
    "ElectricityPricesApiClientTransientError",
    "ElectricityPricesApiClientUnreachableError",
    "ElectricityPricesContract",
    "ElectricityPricesContractState",
    "ElectricityPricesCredentialField",
    "ElectricityPricesHome",
    "ElectricityPricesInterval",
    "ElectricityPricesProvider",
    "ElectricityPricesTibberProvider",
]
