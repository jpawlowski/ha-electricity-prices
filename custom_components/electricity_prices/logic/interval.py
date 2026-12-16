"""The price interval every source delivers, and the form the computation in this package reads."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, tzinfo
from typing import Any

from custom_components.electricity_prices.logic.price.level import calculate_levels
from custom_components.electricity_prices.logic.time import as_utc

QUARTER_HOUR = timedelta(minutes=15)


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesInterval:
    """
    One price with its validity, as a source delivers it.

    Attributes:
        start: Start of the interval, timezone-aware.
        end: End of the interval (exclusive), timezone-aware.
        total: What one kWh costs, in the currency's base unit (EUR, not cent).
        currency: ISO 4217 code.
        energy: The part of the total that pays for the energy itself, or None when the source does not split it.
        tax: The rest of the total: taxes, fees and surcharges, or None when the source does not split it.
        provider_level: The price level the source itself states, or None where it has none.

    """

    start: datetime
    end: datetime
    total: float
    currency: str
    energy: float | None = None
    tax: float | None = None
    provider_level: str | None = None

    def __post_init__(self) -> None:
        """Reject intervals no computation could place on the time axis."""
        if self.start.tzinfo is None or self.end.tzinfo is None:
            msg = "start and end need a timezone"
            raise ValueError(msg)
        if as_utc(self.end) <= as_utc(self.start):
            msg = f"interval ends at or before its start: {self.start.isoformat()}"
            raise ValueError(msg)


def to_quarter_hours(intervals: list[ElectricityPricesInterval]) -> list[ElectricityPricesInterval]:
    """
    Split longer intervals into quarter hours of the same price, sorted by start.

    Raises:
        ValueError: If an interval is not a whole number of quarter hours, or two intervals overlap.

    """
    result: list[ElectricityPricesInterval] = []
    for interval in sorted(intervals, key=lambda item: as_utc(item.start)):
        start, end = as_utc(interval.start), as_utc(interval.end)
        if (end - start) % QUARTER_HOUR:
            msg = f"interval is not a multiple of 15 minutes: {interval.start.isoformat()}"
            raise ValueError(msg)
        if result and start < result[-1].end:
            msg = f"interval overlaps the one before: {interval.start.isoformat()}"
            raise ValueError(msg)
        while start < end:
            result.append(replace(interval, start=start, end=start + QUARTER_HOUR))
            start += QUARTER_HOUR
    return result


def to_price_data(intervals: list[ElectricityPricesInterval], timezone: tzinfo) -> list[dict[str, Any]]:
    """
    Return the quarter hours as the dicts the period, rating and trend computation reads.

    A level the source states wins over the calculated one. `level` is None where neither exists.
    """
    quarters = to_quarter_hours(intervals)
    levels = calculate_levels([(quarter.start, quarter.total) for quarter in quarters])
    return [
        {
            "startsAt": quarter.start.astimezone(timezone),
            "total": quarter.total,
            "energy": quarter.energy,
            "tax": quarter.tax,
            "level": quarter.provider_level or level,
        }
        for quarter, level in zip(quarters, levels, strict=True)
    ]
