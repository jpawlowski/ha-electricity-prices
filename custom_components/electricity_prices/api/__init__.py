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
from .advice import (
    ElectricityPricesAdvice,
    ElectricityPricesAdviceCase,
    ElectricityPricesFeedIn,
    ElectricityPricesPricing,
    advise,
)
from .energy_charts import ElectricityPricesEnergyChartsProvider
from .entsoe import ElectricityPricesEntsoeProvider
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
from .nord_pool import ElectricityPricesNordPoolProvider
from .octopus_germany import ElectricityPricesOctopusGermanyProvider
from .price_basis import ElectricityPricesPriceBasis, ElectricityPricesPricePart
from .provider import ElectricityPricesCredentialField, ElectricityPricesProvider
from .source_profile import ElectricityPricesReservation, ElectricityPricesSourceProfile
from .tibber import ElectricityPricesTibberProvider

PROVIDERS: dict[str, type[ElectricityPricesProvider]] = {
    provider.key: provider
    for provider in (
        ElectricityPricesTibberProvider,
        ElectricityPricesOctopusGermanyProvider,
        ElectricityPricesEnergyChartsProvider,
        ElectricityPricesEntsoeProvider,
        ElectricityPricesNordPoolProvider,
    )
}
"""Every price source by its key, in the order the setup offers them. A new source is added here."""

__all__ = [
    "HOME_DETAILS",
    "PROVIDERS",
    "ElectricityPricesAccount",
    "ElectricityPricesAdvice",
    "ElectricityPricesAdviceCase",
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
    "ElectricityPricesEnergyChartsProvider",
    "ElectricityPricesEntsoeProvider",
    "ElectricityPricesFeedIn",
    "ElectricityPricesHome",
    "ElectricityPricesInterval",
    "ElectricityPricesNordPoolProvider",
    "ElectricityPricesOctopusGermanyProvider",
    "ElectricityPricesPriceBasis",
    "ElectricityPricesPricePart",
    "ElectricityPricesPricing",
    "ElectricityPricesProvider",
    "ElectricityPricesReservation",
    "ElectricityPricesSourceProfile",
    "ElectricityPricesTibberProvider",
    "advise",
]
