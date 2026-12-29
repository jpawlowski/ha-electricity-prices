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
from .epex_predictor import ElectricityPricesEpexPredictorSource
from .exceptions import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientPermissionError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesApiClientUnreachableError,
)
from .forecast import ElectricityPricesForecastSource, normalize_server_url
from .interval import ElectricityPricesInterval
from .nord_pool import ElectricityPricesNordPoolProvider
from .octopus_germany import ElectricityPricesOctopusGermanyProvider
from .price_basis import ElectricityPricesPriceBasis, ElectricityPricesPricePart
from .provider import ElectricityPricesCredentialField, ElectricityPricesPriceSource, ElectricityPricesProvider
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

FORECAST_SOURCE: type[ElectricityPricesForecastSource] = ElectricityPricesEpexPredictorSource
"""The source of price forecasts. A second one needs a choice in the settings of a home."""

__all__ = [
    "FORECAST_SOURCE",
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
    "ElectricityPricesEpexPredictorSource",
    "ElectricityPricesFeedIn",
    "ElectricityPricesForecastSource",
    "ElectricityPricesHome",
    "ElectricityPricesInterval",
    "ElectricityPricesNordPoolProvider",
    "ElectricityPricesOctopusGermanyProvider",
    "ElectricityPricesPriceBasis",
    "ElectricityPricesPricePart",
    "ElectricityPricesPriceSource",
    "ElectricityPricesPricing",
    "ElectricityPricesProvider",
    "ElectricityPricesReservation",
    "ElectricityPricesSourceProfile",
    "ElectricityPricesTibberProvider",
    "advise",
    "normalize_server_url",
]
