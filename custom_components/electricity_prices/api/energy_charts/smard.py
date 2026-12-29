"""
The same day-ahead prices from SMARD, the market data portal of the German Federal Network Agency.

It serves the files its own website reads, one per week. They are quick and reliable, but undocumented, so they only
stand in when Energy-Charts does not answer.
"""

from datetime import UTC, date, datetime, time, timedelta
import json
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientTransientError
from custom_components.electricity_prices.api.http import async_get

from .zones import SMARD_IDS

if TYPE_CHECKING:
    import aiohttp

    from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone, SpotPrice

URL = "https://www.smard.de/app/chart_data"
REQUEST_TIMEOUT = 15

# The first delivery day of quarter-hourly day-ahead prices; hourly ones before are in a series of their own
QUARTER_HOURLY_SINCE = date(2025, 10, 1)


async def async_get_smard_prices(
    session: aiohttp.ClientSession, user_agent: str, zone: ElectricityPricesZone, start: datetime, end: datetime
) -> list[SpotPrice]:
    """Return the prices of a zone from start (inclusive) to end (exclusive)."""
    # Two times of one zone are compared by the clock on the wall, which repeats an hour in autumn
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    change = datetime.combine(QUARTER_HOURLY_SINCE, time(), ZoneInfo(zone.timezone))
    result: list[SpotPrice] = []
    for resolution, length, first, last in (
        ("hour", timedelta(hours=1), start, min(end, change)),
        ("quarterhour", timedelta(minutes=15), max(start, change), end),
    ):
        if first < last:
            result += await _async_get_series(session, user_agent, zone, first, last, resolution, length)
    return result


async def _async_get_series(
    session: aiohttp.ClientSession,
    user_agent: str,
    zone: ElectricityPricesZone,
    start: datetime,
    end: datetime,
    resolution: str,
    length: timedelta,
) -> list[SpotPrice]:
    """Return the prices of one series, from the index of its weekly files and each file the range touches."""
    series_id = SMARD_IDS[zone.code]

    async def async_get_file(name: str) -> str:
        return await async_get(
            session, f"{URL}/{series_id}/DE/{name}.json", user_agent=user_agent, timeout=REQUEST_TIMEOUT
        )

    result: list[SpotPrice] = []
    try:
        weeks: list[int] = sorted(json.loads(await async_get_file(f"index_{resolution}"))["timestamps"])
        for week, following in zip(weeks, [*weeks[1:], None], strict=True):
            if _moment(week) >= end or (following is not None and _moment(following) <= start):
                continue
            body = await async_get_file(f"{series_id}_DE_{resolution}_{week}")
            for milliseconds, price in json.loads(body)["series"]:
                starts_at = _moment(milliseconds)
                # Hours still to come are listed without a price
                if price is not None and start <= starts_at < end:
                    result.append((starts_at, starts_at + length, float(price)))
    except (KeyError, TypeError, ValueError) as error:
        msg = f"SMARD sent an answer in an unknown form: {error!r}"
        raise ElectricityPricesApiClientTransientError(msg) from error
    return result


def _moment(milliseconds: int) -> datetime:
    """Return a timestamp of SMARD as a moment in UTC."""
    return datetime.fromtimestamp(milliseconds / 1000, UTC)
