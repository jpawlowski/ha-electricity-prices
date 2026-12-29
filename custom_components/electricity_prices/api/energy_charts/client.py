"""Day-ahead prices from the public API of Energy-Charts (Fraunhofer ISE)."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from itertools import pairwise
import json
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientTransientError
from custom_components.electricity_prices.api.http import async_get

if TYPE_CHECKING:
    import aiohttp

    from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone, SpotPrice

URL = "https://api.energy-charts.info/price"
UNIT = "EUR/MWh"
# Short, because the setup dialog waits for it and SMARD stands in
REQUEST_TIMEOUT = 10

QUARTER_HOUR = timedelta(minutes=15)
HOUR = timedelta(hours=1)
# The first delivery day of quarter-hourly day-ahead prices begins then, in Central European Time
QUARTER_HOURLY_SINCE = datetime(2025, 9, 30, 22, tzinfo=UTC)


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

    hourly = _step(starts, before=True)
    quarterly = _step(starts, before=False)
    result: list[SpotPrice] = []
    for start, price in spot:
        if price is not None:
            result.append((start, start + (hourly if start < QUARTER_HOURLY_SINCE else quarterly), price))
    return result


def _step(starts: list[datetime], *, before: bool) -> timedelta:
    """
    Return how long the intervals are on one side of the change to quarter hours.

    It is the most frequent distance between two of them, because an answer can have a gap: three quarter hours missing
    make a distance of an hour. Where an answer does not show it, the date does.
    """
    side = [start for start in starts if (start < QUARTER_HOURLY_SINCE) is before]
    distances = Counter(later - earlier for earlier, later in pairwise(side))
    known = [length for length in (QUARTER_HOUR, HOUR) if distances[length]]
    if not known:
        return HOUR if before else QUARTER_HOUR
    return max(known, key=lambda length: distances[length])
