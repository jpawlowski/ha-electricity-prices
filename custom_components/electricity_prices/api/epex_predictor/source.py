"""
Forecasts of EpexPredictor (https://github.com/b3nn0/EpexPredictor), from the public server or a self-hosted one.

`/prices` answers with `{"prices": [{"startsAt", "total"}], "knownUntil"}`, a price for every quarter hour from now on,
published ones included up to `knownUntil`, which the integration does not need: it knows what its own source published.
"""

from datetime import UTC, datetime, timedelta
import json
import math
from typing import TYPE_CHECKING, Any, override

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientTransientError
from custom_components.electricity_prices.api.exchange_price import async_to_intervals
from custom_components.electricity_prices.api.exchange_rate import ElectricityPricesExchangeRates
from custom_components.electricity_prices.api.forecast import ElectricityPricesForecastSource
from custom_components.electricity_prices.api.http import async_get

if TYPE_CHECKING:
    import aiohttp

    from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone, SpotPrice
    from custom_components.electricity_prices.api.interval import ElectricityPricesInterval

# The first request for a region makes the server train its model, which takes a while
REQUEST_TIMEOUT = 90
QUARTER_HOUR = timedelta(minutes=15)

# The regions of the server, by the zone codes used here
REGIONS = {
    "DE-LU": "DE",
    **{code: code for code in ("AT", "BE", "FR", "NL", "SE1", "SE2", "SE3", "SE4", "DK1", "DK2", "ES", "PT")},
}


class ElectricityPricesEpexPredictorSource(ElectricityPricesForecastSource):
    """A statistical model of the day-ahead prices, fed with weather, load and past prices."""

    key = "epex_predictor"
    name = "EpexPredictor"
    url = "https://github.com/b3nn0/EpexPredictor"
    data_credit = "EpexPredictor (Energy-Charts.info, ENTSO-E, Open-Meteo.com)"
    default_server = "https://epexpredictor.batzill.com"
    zones = frozenset(REGIONS)

    @override
    def __init__(self, server: str, *, session: aiohttp.ClientSession, user_agent: str) -> None:
        super().__init__(server, session=session, user_agent=user_agent)
        self._rates = ElectricityPricesExchangeRates(session, user_agent)

    @override
    async def async_get_forecast(self, zone: ElectricityPricesZone) -> list[ElectricityPricesInterval]:
        """Return the prices the server expects from now on, per kWh in the currency of the zone."""
        body = await async_get(
            self._session,
            f"{self._server}/prices",
            user_agent=self._user_agent,
            timeout=REQUEST_TIMEOUT,
            params={"region": REGIONS[zone.code], "unit": "EUR_PER_MWH", "timezone": "UTC"},
        )
        return await async_to_intervals(parse_forecast(body), zone, self._rates)


def parse_forecast(body: str) -> list[SpotPrice]:
    """Translate an answer: a price per MWh in euro for each quarter hour."""
    try:
        answer: dict[str, Any] = json.loads(body)
        spot = dict(map(_parse_price, answer["prices"]))
    except (KeyError, TypeError, ValueError) as error:
        msg = f"EpexPredictor sent an answer in an unknown form: {error!r}"
        raise ElectricityPricesApiClientTransientError(msg) from error
    if not spot:
        msg = "EpexPredictor sent no prices"
        raise ElectricityPricesApiClientTransientError(msg)
    return [(start, start + QUARTER_HOUR, price) for start, price in sorted(spot.items())]


def _parse_price(item: dict[str, Any]) -> tuple[datetime, float]:
    """Return the start in UTC and the price of one quarter hour."""
    start = datetime.fromisoformat(item["startsAt"])
    price = item["total"]
    if start.tzinfo is None or isinstance(price, bool) or not math.isfinite(price):
        msg = f"a price without offset or without a number: {item!r}"
        raise ValueError(msg)
    return start.astimezone(UTC), float(price)
