"""The outlook for a house, and where it comes from."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

QUARTER_HOUR = timedelta(minutes=15)
HOUR = timedelta(hours=1)


class Origin(StrEnum):
    """Where the values of a part come from."""

    MEASURED = "measured"
    """The meters of the last weeks."""
    FORECAST = "forecast"
    FIXED = "fixed"
    """One value the user gave."""
    NOTHING = "nothing"
    """Nobody knows, and every value is 0."""


class ProblemKind(StrEnum):
    """What is missing or cannot be right."""

    NO_DASHBOARD = "no_dashboard"
    """The Energy dashboard is not set up, not loaded or cannot be read."""
    NO_GRID_METER = "no_grid_meter"
    """No meter of the grid is in the dashboard, without which the consumption cannot be worked out."""
    METER_WITHOUT_DATA = "meter_without_data"
    """A meter of the dashboard has no statistics. The subject is its statistic ID."""
    METER_STOPPED = "meter_stopped"
    """A meter has given no value for days. The subject is its statistic ID."""
    METER_COUNTS_BOTH_WAYS = "meter_counts_both_ways"
    """
    A meter for one direction also counts backwards, though there is another one for the other direction, so nobody can
    tell what was counted twice. The subject is its statistic ID.
    """
    TOO_FEW_DAYS = "too_few_days"
    """There are too few measured days to tell anything."""
    FEW_DAYS = "few_days"
    """There are measured days, but not enough to tell an ordinary day well."""
    NEGATIVE_CONSUMPTION = "negative_consumption"
    """More left the house than came in, again and again: a meter is missing or the wrong way round."""
    NO_CONSUMPTION_AT_TIMES = "no_consumption_at_times"
    """The house seems to use nothing for many hours, as it does with a battery nobody measures."""
    BATTERY_NOT_MEASURED = "battery_not_measured"
    """There is a battery, but the dashboard has none, so its charging counts as consumption."""
    SUN_WITHOUT_FORECAST = "sun_without_forecast"
    """A solar system of the dashboard has no forecast. The subject is its statistic ID."""
    FORECAST_UNAVAILABLE = "forecast_unavailable"
    """A forecast gave no answer. The subject is the ID of its config entry."""
    FORECAST_OUTDATED = "forecast_outdated"
    """A forecast has given no answer for hours, and its last one is used. The subject is the ID of its config entry."""
    FORECAST_ENDS_EARLY = "forecast_ends_early"
    """A forecast knows less than was asked for. After its end, its sun counts as 0."""


@dataclass(frozen=True, slots=True)
class Problem:
    """One thing that is missing or implausible."""

    kind: ProblemKind
    subject: str | None = None


@dataclass(frozen=True, slots=True)
class Part:
    """The consumption or the sun of each quarter hour."""

    origin: Origin
    kwh: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class Household:
    """What is expected of a house, from the first quarter hour without a gap until the end."""

    starts: tuple[datetime, ...]
    consumption: Part
    sun: Part
    problems: tuple[Problem, ...] = ()
    sun_known_until: datetime | None = None
    """The end of the forecast that ends first, None without any."""
    has_battery: bool = False
    """Whether the house has a battery, which neither the consumption nor the sun left over accounts for."""


def quarter_hours_between(start: datetime, end: datetime) -> tuple[datetime, ...]:
    """Return the start of each quarter hour from the one `start` lies in until `end`, in UTC."""
    moment = start.astimezone(UTC)
    moment = moment.replace(minute=moment.minute // 15 * 15, second=0, microsecond=0)
    until = end.astimezone(UTC)
    result = []
    while moment < until:
        result.append(moment)
        moment += QUARTER_HOUR
    return tuple(result)
