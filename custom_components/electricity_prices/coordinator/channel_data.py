"""The prices of one channel, as the coordinator hands them to the entities."""

from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from typing import Any

from custom_components.electricity_prices.logic.interval import (
    QUARTER_HOUR,
    ElectricityPricesInterval,
    to_price_data,
    to_quarter_hours,
)


@dataclass(frozen=True, slots=True)
class ElectricityPricesChannelData:
    """
    Quarter-hour prices of one channel, sorted and without overlaps.

    Attributes:
        timezone: The timezone the channel's days run in.
        intervals: One interval per quarter hour, in UTC.
        price_data: The same quarter hours as the dicts the computation in `logic/` reads.

    """

    timezone: tzinfo
    intervals: tuple[ElectricityPricesInterval, ...]
    price_data: tuple[dict[str, Any], ...]

    @classmethod
    def from_intervals(
        cls, intervals: list[ElectricityPricesInterval], timezone: tzinfo
    ) -> ElectricityPricesChannelData:
        """Build the data from what a source delivered."""
        quarters = to_quarter_hours(intervals)
        return cls(
            timezone=timezone,
            intervals=tuple(quarters),
            price_data=tuple(to_price_data(quarters, timezone)),
        )

    @property
    def currency(self) -> str | None:
        """Return the currency of the prices, or None while there are none."""
        return self.intervals[-1].currency if self.intervals else None

    def interval_at(self, moment: datetime, offset: int = 0) -> ElectricityPricesInterval | None:
        """Return the quarter hour `offset` places from the one that contains the moment."""
        moment += offset * QUARTER_HOUR
        return next((interval for interval in self.intervals if interval.start <= moment < interval.end), None)

    def covers_until(self, moment: datetime) -> bool:
        """Return whether the prices reach up to the moment."""
        return bool(self.intervals) and self.intervals[-1].end >= moment

    def midnight(self, moment: datetime, days: int = 0) -> datetime:
        """Return the start of the channel's day `days` after the one that contains the moment."""
        return midnight(moment, self.timezone, days)


def midnight(moment: datetime, timezone: tzinfo, days: int = 0) -> datetime:
    """Return local midnight `days` after the day that contains the moment, across clock changes."""
    day = moment.astimezone(timezone).date() + timedelta(days=days)
    return datetime(day.year, day.month, day.day, tzinfo=timezone)
