"""Day-ahead prices from the public API of Energy-Charts (Fraunhofer ISE)."""

from datetime import UTC, datetime, timedelta
import json
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientTransientError

from .http import async_get

if TYPE_CHECKING:
    import aiohttp

    from .zones import ElectricityPricesZone

URL = "https://api.energy-charts.info/price"
UNIT = "EUR/MWh"
# Short, because the setup dialog waits for it and SMARD stands in
REQUEST_TIMEOUT = 10

QUARTER_HOUR = timedelta(minutes=15)
HOUR = timedelta(hours=1)

type SpotPrice = tuple[datetime, datetime, float]
"""Start and end in UTC, and the price in EUR per MWh."""


async def async_get_energy_charts_prices(
    session: aiohttp.ClientSession, user_agent: str, zone: ElectricityPricesZone, start: datetime, end: datetime
) -> list[SpotPrice]:
    """Return the prices of a zone from start (inclusive) to end (exclusive)."""
    local = ZoneInfo(zone.timezone)
    body = await async_get(
        session,
        URL,
        user_agent=user_agent,
        timeout=REQUEST_TIMEOUT,
        # Whole days, the last one included
        params={
            "bzn": zone.code,
            "start": start.astimezone(local).date().isoformat(),
            "end": (end - timedelta(microseconds=1)).astimezone(local).date().isoformat(),
        },
    )
    return [price for price in parse_prices(body) if start <= price[0] < end]


def parse_prices(body: str) -> list[SpotPrice]:
    """Translate an answer: two lists of equal length, with null where a price is missing."""
    try:
        answer: dict[str, Any] = json.loads(body)
        seconds, prices, unit = answer["unix_seconds"], answer["price"], answer["unit"]
        starts = [datetime.fromtimestamp(second, UTC) for second in seconds]
        spot = [(start, price if price is None else float(price)) for start, price in zip(starts, prices, strict=True)]
    except (KeyError, TypeError, ValueError) as error:
        msg = f"Energy-Charts sent an answer in an unknown form: {error!r}"
        raise ElectricityPricesApiClientTransientError(msg) from error
    if str(unit).replace(" ", "") != UNIT:
        msg = f"Energy-Charts sent prices in {unit!r} instead of {UNIT!r}"
        raise ElectricityPricesApiClientTransientError(msg)

    result: list[SpotPrice] = []
    for index, (start, price) in enumerate(spot):
        # The last interval of an answer is as long as the one before it
        neighbour = starts[index + 1] - start if index + 1 < len(starts) else start - starts[index - 1]
        length = HOUR if neighbour == HOUR else QUARTER_HOUR
        if price is not None:
            result.append((start, start + length, price))
    return result
