"""Day-ahead prices from the data portal of Nord Pool."""

from datetime import UTC, date, datetime, timedelta
import json
import math
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientTransientError
from custom_components.electricity_prices.api.http import async_get

if TYPE_CHECKING:
    from collections.abc import Callable

    import aiohttp

    from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone, SpotPrice

URL = "https://dataportal-api.nordpoolgroup.com/api/DayAheadPrices"
REQUEST_TIMEOUT = 30
FINAL = "Final"
# A delivery day runs from midnight to midnight in Central European Time, whatever the zone
MARKET_TIMEZONE = ZoneInfo("Europe/Oslo")

AREAS = {
    "DE-LU": "GER",
    "AT": "AT",
    "BE": "BE",
    "BG": "BG",
    "DK1": "DK1",
    "DK2": "DK2",
    "EE": "EE",
    "FI": "FI",
    "FR": "FR",
    "LT": "LT",
    "LV": "LV",
    "NL": "NL",
    "NO1": "NO1",
    "NO2": "NO2",
    "NO3": "NO3",
    "NO4": "NO4",
    "NO5": "NO5",
    "PL": "PL",
    "RO": "TEL",
    "SE1": "SE1",
    "SE2": "SE2",
    "SE3": "SE3",
    "SE4": "SE4",
}
"""What Nord Pool calls each bidding zone."""


async def async_get_nord_pool_prices(
    session: aiohttp.ClientSession,
    user_agent: str,
    zone: ElectricityPricesZone,
    start: datetime,
    end: datetime,
    *,
    before_request: Callable[[], None],
) -> list[SpotPrice]:
    """
    Return the final prices of a zone from start (inclusive) to end (exclusive), in the currency of the zone.

    Args:
        session: The HTTP session to use.
        user_agent: What every request names itself with.
        zone: The bidding zone.
        start: Where the range starts.
        end: Where it ends.
        before_request: Called before each request, and raises if there must be none.

    """
    day = start.astimezone(MARKET_TIMEZONE).date()
    last = (end - timedelta(microseconds=1)).astimezone(MARKET_TIMEZONE).date()
    result = []
    while day <= last:
        before_request()
        result += await _async_get_day(session, user_agent, zone, day)
        day += timedelta(days=1)
    return [price for price in result if start <= price[0] < end]


async def _async_get_day(
    session: aiohttp.ClientSession, user_agent: str, zone: ElectricityPricesZone, day: date
) -> list[SpotPrice]:
    """Return the prices of one delivery day."""
    body = await async_get(
        session,
        URL,
        user_agent=user_agent,
        timeout=REQUEST_TIMEOUT,
        params={
            "date": day.isoformat(),
            "market": "DayAhead",
            "deliveryArea": AREAS[zone.code],
            "currency": zone.currency,
        },
    )
    return parse_prices(body, AREAS[zone.code], zone.currency)


def parse_prices(body: str, area: str, currency: str) -> list[SpotPrice]:
    """
    Translate the answer for one delivery day of one area.

    An empty one means that there are no prices yet. So do preliminary prices: the interval pool would keep them.
    """
    if not body.strip():
        return []
    try:
        answer = json.loads(body)
        entries = answer["multiAreaEntries"]
        if not entries:
            return []
        if not _is_final(answer, area):
            return []
        if answer["currency"] != currency:
            msg = f"Nord Pool sent prices in {answer['currency']} instead of {currency}"
            raise ElectricityPricesApiClientTransientError(msg)
        result = [
            (_moment(entry["deliveryStart"]), _moment(entry["deliveryEnd"]), price)
            for entry in entries
            if (price := _price(entry["entryPerArea"][area])) is not None
        ]
    except (KeyError, TypeError, ValueError) as error:
        msg = f"Nord Pool sent an answer in an unknown form: {error!r}"
        raise ElectricityPricesApiClientTransientError(msg) from error
    return result


def _is_final(answer: dict[str, Any], area: str) -> bool:
    """Return whether the prices of an area are settled. An answer that does not say is in an unknown form."""
    states = [state["state"] for state in answer["areaStates"] if area in state["areas"]]
    if not states:
        msg = f"no state of area {area}"
        raise ValueError(msg)
    return all(state == FINAL for state in states)


def _price(value: Any) -> float | None:
    """Return a price of an answer, or None where it has none."""
    if value is None:
        return None
    if isinstance(value, bool) or not math.isfinite(value):
        msg = f"price {value}"
        raise ValueError(msg)
    return float(value)


def _moment(text: str) -> datetime:
    """Return a time of an answer, which is always UTC."""
    return datetime.fromisoformat(text).astimezone(UTC)
