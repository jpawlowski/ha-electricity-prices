"""
Forecasts of EpexPredictor (https://github.com/b3nn0/EpexPredictor), from the public server or a self-hosted one.

`/prices` answers with `{"prices": [{"startsAt", "total"}], "knownUntil"}`, a price for every quarter hour from now on,
published ones included up to `knownUntil`, which the integration does not need: it knows what its own source published.
"""

from datetime import UTC, datetime, timedelta
from itertools import pairwise
import json
import math
from typing import TYPE_CHECKING, Any, ClassVar, override

from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
)
from custom_components.electricity_prices.api.exchange_price import async_to_intervals
from custom_components.electricity_prices.api.exchange_rate import ElectricityPricesExchangeRates
from custom_components.electricity_prices.api.forecast import ElectricityPricesForecastSource
from custom_components.electricity_prices.api.http import async_get

if TYPE_CHECKING:
    from collections.abc import Callable

    import aiohttp

    from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone, SpotPrice
    from custom_components.electricity_prices.api.interval import ElectricityPricesInterval

# The first request for a region makes the server train its model, which takes a while
REQUEST_TIMEOUT = 90
QUARTER_HOUR = timedelta(minutes=15)
HOUR = timedelta(hours=1)
# The pause after a refusal that names no time
DEFAULT_PAUSE = timedelta(hours=1)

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

    # Per server, and for the whole class: a reload creates a new source, and the server still wants its rest
    _paused_until: ClassVar[dict[str, datetime]] = {}

    @override
    def __init__(
        self, server: str, *, session: aiohttp.ClientSession, user_agent: str, now: Callable[[], datetime]
    ) -> None:
        super().__init__(server, session=session, user_agent=user_agent, now=now)
        self._rates = ElectricityPricesExchangeRates(session, user_agent)

    @override
    async def async_get_forecast(self, zone: ElectricityPricesZone) -> list[ElectricityPricesInterval]:
        """Return the prices the server expects from now on, per kWh in the currency of the zone."""
        now = self._now()
        if (until := self._paused_until.get(self._server)) and now < until:
            raise ElectricityPricesApiClientRateLimitError(math.ceil((until - now).total_seconds()))
        try:
            body = await async_get(
                self._session,
                f"{self._server}/prices",
                user_agent=self._user_agent,
                timeout=REQUEST_TIMEOUT,
                params={"region": REGIONS[zone.code], "unit": "EUR_PER_MWH", "timezone": "UTC"},
            )
        except ElectricityPricesApiClientRateLimitError as error:
            pause = DEFAULT_PAUSE if error.retry_after is None else timedelta(seconds=error.retry_after)
            self._paused_until[self._server] = now + pause
            raise
        return await async_to_intervals(parse_forecast(body), zone, self._rates)


def parse_forecast(body: str) -> list[SpotPrice]:
    """
    Translate an answer into a price per MWh in euro for each quarter hour.

    A price lasts until the next one where that is an hour later, else a quarter hour. An answer with a broken entry is
    refused as a whole. The error says where it is broken and nothing of what the server sent.
    """
    prices: list[tuple[datetime, float]] = []
    try:
        answer: dict[str, Any] = json.loads(body)
        # One at a time, so that the length says which entry broke
        prices.extend(map(_parse_price, answer["prices"]))
        return _to_quarters(prices)
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError) as error:
        msg = f"EpexPredictor sent an answer in an unknown form: {type(error).__name__} after {len(prices)} prices"
        raise ElectricityPricesApiClientTransientError(msg) from None


def _parse_price(item: dict[str, Any]) -> tuple[datetime, float]:
    """Return the start in UTC and the price of one entry."""
    start = datetime.fromisoformat(item["startsAt"])
    price = item["total"]
    if start.tzinfo is None or isinstance(price, bool) or not math.isfinite(price):
        msg = "a price without offset or without a number"
        raise ValueError(msg)
    start = start.astimezone(UTC)
    if start.minute % 15 or start.second or start.microsecond:
        msg = "a start off the quarter hour"
        raise ValueError(msg)
    return start, float(price)


def _to_quarters(prices: list[tuple[datetime, float]]) -> list[SpotPrice]:
    """Return each price for the quarter hours it lasts."""
    if not prices:
        msg = "no prices"
        raise ValueError(msg)
    if any(later <= earlier for (earlier, _), (later, _) in pairwise(prices)):
        msg = "times out of order"
        raise ValueError(msg)
    result: list[SpotPrice] = []
    for index, (start, price) in enumerate(prices):
        # The last one is as long as the one before it
        if index + 1 < len(prices):
            length = prices[index + 1][0] - start
        else:
            length = start - prices[index - 1][0] if index else QUARTER_HOUR
        quarters = 4 if length == HOUR else 1
        result += [(start + QUARTER_HOUR * each, start + QUARTER_HOUR * (each + 1), price) for each in range(quarters)]
    return result
