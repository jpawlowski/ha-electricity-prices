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
from .entsoe import ElectricityPricesEntsoeService
from .epex_predictor import ElectricityPricesEpexPredictorSource
from .exceptions import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientPermissionError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesApiClientUnreachableError,
    with_delivered,
)
from .exchange import CONF_SERVICES, ElectricityPricesExchangeProvider
from .exchange_service import ElectricityPricesExchangeService
from .forecast import ElectricityPricesForecastSource, normalize_server_url
from .interval import ElectricityPricesInterval
from .nord_pool import ElectricityPricesNordPoolService
from .octopus_germany import ElectricityPricesOctopusGermanyProvider
from .price_basis import ElectricityPricesPriceBasis, ElectricityPricesPricePart
from .provider import ElectricityPricesCredentialField, ElectricityPricesPriceSource, ElectricityPricesProvider
from .smard import ElectricityPricesSmardService
from .smard.wind_sun import (
    FORECAST_ZONE as WIND_SUN_FORECAST_ZONE,
    WIND_SUN_CREDIT,
    WIND_SUN_REGIONS,
    ElectricityPricesWindSunSource,
)
from .tibber import ElectricityPricesTibberProvider

PROVIDERS: dict[str, type[ElectricityPricesProvider]] = {
    provider.key: provider
    for provider in (
        ElectricityPricesTibberProvider,
        ElectricityPricesOctopusGermanyProvider,
        ElectricityPricesExchangeProvider,
    )
}
"""Every price source by its key, in the order the setup offers them. A new source is added here."""

EXCHANGE_SERVICES = ElectricityPricesExchangeProvider.services
"""The services of exchange prices by their key, in the order the setup offers them."""

FORECAST_SOURCE: type[ElectricityPricesForecastSource] = ElectricityPricesEpexPredictorSource
"""The source of price forecasts. A second one needs a choice in the settings of a home."""

__all__ = [
    "CONF_SERVICES",
    "EXCHANGE_SERVICES",
    "FORECAST_SOURCE",
    "HOME_DETAILS",
    "PROVIDERS",
    "WIND_SUN_CREDIT",
    "WIND_SUN_FORECAST_ZONE",
    "WIND_SUN_REGIONS",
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
    "ElectricityPricesEntsoeService",
    "ElectricityPricesEpexPredictorSource",
    "ElectricityPricesExchangeProvider",
    "ElectricityPricesExchangeService",
    "ElectricityPricesForecastSource",
    "ElectricityPricesHome",
    "ElectricityPricesInterval",
    "ElectricityPricesNordPoolService",
    "ElectricityPricesOctopusGermanyProvider",
    "ElectricityPricesPriceBasis",
    "ElectricityPricesPricePart",
    "ElectricityPricesPriceSource",
    "ElectricityPricesProvider",
    "ElectricityPricesSmardService",
    "ElectricityPricesTibberProvider",
    "ElectricityPricesWindSunSource",
    "normalize_server_url",
    "with_delivered",
]
