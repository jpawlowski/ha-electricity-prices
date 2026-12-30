"""The forecasts of the sun, put onto quarter hours."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
import itertools

from .model import HOUR, QUARTER_HOUR


@dataclass(frozen=True, slots=True)
class SolarPeriod:
    """What the sun brings between two moments."""

    start: datetime
    end: datetime
    kwh: float

    @property
    def hours(self) -> float:
        """Return its length."""
        return (self.end - self.start) / HOUR

    @property
    def power(self) -> float:
        """Return its mean power in kW."""
        return self.kwh / self.hours

    @property
    def middle(self) -> datetime:
        """Return the moment in its middle."""
        return self.start + (self.end - self.start) / 2


@dataclass(frozen=True, slots=True)
class SolarForecast:
    """What one forecast says, and until when it says anything."""

    periods: tuple[SolarPeriod, ...]
    known_until: datetime


@dataclass(frozen=True, slots=True)
class SolarOutlook:
    """All forecasts together, in kWh for each quarter hour asked for."""

    kwh: tuple[float, ...]
    known_until: datetime | None


def parse_forecast(wh_hours: Mapping[str, float], zone: tzinfo) -> SolarForecast | None:
    """
    Return a forecast as the integrations give it: the energy in Wh by the start of each period, as ISO timestamps.

    A period lasts until the next one, but at most an hour, because nights are left out. For the same reason a day with
    any value is known as a whole, and hours without one bring nothing.

    Args:
        wh_hours: The forecast. Timestamps without a time zone are on the clock of the house.
        zone: The time zone of the house.

    Returns:
        The forecast, or None if it holds nothing that can be read.

    """
    values: dict[datetime, float] = {}
    for timestamp, energy in wh_hours.items():
        try:
            moment = datetime.fromisoformat(timestamp)
            value = max(0.0, float(energy)) / 1000
        except TypeError, ValueError:
            continue
        values[(moment if moment.tzinfo else moment.replace(tzinfo=zone)).astimezone(UTC)] = value
    if not values:
        return None
    starts = sorted(values)
    lengths = [min(after - start, HOUR) for start, after in itertools.pairwise(starts)]
    lengths.append(lengths[-1] if lengths else HOUR)
    periods = tuple(
        SolarPeriod(start, start + length, values[start]) for start, length in zip(starts, lengths, strict=True)
    )
    return SolarForecast(periods, _end_of_day(starts[-1].astimezone(zone).date(), zone))


def combine_forecasts(forecasts: Sequence[SolarForecast], starts: Sequence[datetime]) -> SolarOutlook:
    """Return the sum of the forecasts for these quarter hours, 0 where they say nothing."""
    total = dict.fromkeys(starts, 0.0)
    for forecast in forecasts:
        for quarter, kwh in _spread(forecast.periods):
            if quarter in total:
                total[quarter] += kwh
    return SolarOutlook(
        tuple(total[start] for start in starts),
        min((forecast.known_until for forecast in forecasts), default=None),
    )


def _spread(periods: Sequence[SolarPeriod]) -> Iterable[tuple[datetime, float]]:
    """
    Yield what each period brings in each quarter hour it touches.

    Within a period the power rises or falls towards that of its neighbours, so that the sun does not come in steps. The
    energy of the period stays what the forecast says.
    """
    for number, period in enumerate(periods):
        if not period.kwh:
            continue
        slope = _slope(periods, number)
        quarter = period.start - (period.start - datetime.min.replace(tzinfo=UTC)) % QUARTER_HOUR
        while quarter < period.end:
            start, end = max(quarter, period.start), min(quarter + QUARTER_HOUR, period.end)
            offset = (start + (end - start) / 2 - period.middle) / HOUR
            yield quarter, (end - start) / HOUR * (period.power + slope * offset)
            quarter += QUARTER_HOUR


def _slope(periods: Sequence[SolarPeriod], number: int) -> float:
    """Return how fast the power changes within a period, in kW per hour, never so fast that it would fall below 0."""
    period = periods[number]
    before = periods[number - 1] if number and periods[number - 1].end == period.start else None
    after = periods[number + 1] if number + 1 < len(periods) and periods[number + 1].start == period.end else None
    # Beside a period without a neighbour it is night
    length = timedelta(hours=period.hours)
    earlier = (before.middle, before.power) if before else (period.middle - length, 0.0)
    later = (after.middle, after.power) if after else (period.middle + length, 0.0)
    slope = (later[1] - earlier[1]) / ((later[0] - earlier[0]) / HOUR)
    limit = 2 * period.power / period.hours
    return max(-limit, min(limit, slope))


def _end_of_day(day: date, zone: tzinfo) -> datetime:
    """Return the midnight a day ends with, in UTC."""
    return datetime.combine(day + timedelta(days=1), time(), zone).astimezone(UTC)
