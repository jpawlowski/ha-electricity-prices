"""The form the pool stores prices in, made from what a price source delivers."""

from datetime import UTC, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.time_travel import QUARTER_HOURLY_SINCE
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from custom_components.electricity_prices.api import ElectricityPricesInterval

QUARTER_HOUR = timedelta(minutes=15)

# Hourly before, quarter-hourly after; hourly prices from before are stored as they are
RESOLUTION_CHANGE_DATETIME = datetime.combine(QUARTER_HOURLY_SINCE, time(), UTC)


def to_pool_intervals(intervals: list[ElectricityPricesInterval], timezone: str | None) -> list[dict[str, Any]]:
    """
    Return the prices as the pool stores them: quarter hours that start on the home's clock.

    Longer intervals are split into quarter hours of the same price. `level` is missing where the source has none.

    Args:
        intervals: Prices as a source delivers them, in any time zone.
        timezone: Name of the home's time zone, or None for Home Assistant's.

    """
    zone = ZoneInfo(timezone) if timezone else dt_util.get_default_time_zone()
    result: list[dict[str, Any]] = []
    for interval in intervals:
        start, end = interval.start.astimezone(UTC), interval.end.astimezone(UTC)
        split = interval.start.astimezone(zone).date() >= QUARTER_HOURLY_SINCE
        while start < end:
            stored = {
                "startsAt": start.astimezone(zone).isoformat(),
                "total": interval.total,
                "energy": interval.energy,
                "tax": interval.tax,
            }
            if interval.level is not None:
                stored["level"] = interval.level
            if interval.delivered_by is not None:
                stored["delivered_by"] = interval.delivered_by
            result.append(stored)
            start = start + QUARTER_HOUR if split else end
    return result
