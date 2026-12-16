"""The time a price channel shows: how far it is shifted, and one fixed moment per pass."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo

from .interval import QUARTER_HOUR
from .time import shift_real_time


@dataclass(frozen=True, slots=True)
class ElectricityPricesTimeShift:
    """
    How far the clock of a channel is behind the real one.

    It is resolved anew for every pass instead of being stored as a timedelta: the distance to the same date of
    another year changes with leap years, and a clock change in between would move the time of day.

    Attributes:
        days: Days back. Ignored when `years` is set.
        years: Years back, to the same month and day.
        hours: Hours back, in addition.
        minutes: Minutes back, in addition.

    """

    days: int = 0
    years: int = 0
    hours: int = 0
    minutes: int = 0

    def __post_init__(self) -> None:
        """Reject a shift into the future, where there are no prices."""
        if min(self.days, self.years, self.hours, self.minutes) < 0:
            msg = "a channel can only look back"
            raise ValueError(msg)

    @property
    def is_live(self) -> bool:
        """Return whether the channel shows the real time."""
        return self == ElectricityPricesTimeShift()

    def resolve(self, real_now: datetime) -> datetime | None:
        """
        Return the time the channel shows at `real_now`, in the same timezone.

        None means the date does not exist: 29 February in a year without one. No other date may stand in for it,
        because a comparison with the wrong day is worse than none.
        """
        if self.is_live:
            return real_now
        target = self._target_date(real_now.date())
        if target is None:
            return None
        same_time = real_now.replace(year=target.year, month=target.month, day=target.day, fold=0)
        return shift_real_time(same_time, -timedelta(hours=self.hours, minutes=self.minutes))

    def _target_date(self, today: date) -> date | None:
        if not self.years:
            return today - timedelta(days=self.days)
        try:
            return today.replace(year=today.year - self.years)
        except ValueError:
            return None


@dataclass(frozen=True, slots=True)
class ElectricityPricesMoment:
    """
    The time of a channel, held still for one pass, so that everything computed in it sees the same day.

    It is the `TimeSource` of the computation in this package. Days are those of the timezone of `instant`.
    """

    instant: datetime

    def __post_init__(self) -> None:
        """Reject a time without a timezone, which has no day."""
        if self.instant.tzinfo is None:
            msg = "the moment needs a timezone"
            raise ValueError(msg)

    def now(self) -> datetime:
        """Return the moment."""
        return self.instant

    def start_of_local_day(self, dt: datetime | None = None) -> datetime:
        """Return midnight of the day of `dt` (default: the moment)."""
        return midnight(dt or self.instant, self._timezone)

    def get_interval_time(self, interval: dict) -> datetime | None:
        """Return the start of an interval in the channel's timezone."""
        starts_at = interval.get("startsAt")
        if not starts_at:
            return None
        if isinstance(starts_at, str):
            starts_at = datetime.fromisoformat(starts_at)
        return starts_at.astimezone(self._timezone)

    def get_interval_duration(self) -> timedelta:
        """Return the length of one interval."""
        return QUARTER_HOUR

    def get_interval_end(self, start: datetime) -> datetime:
        """Return the end of the interval that begins at `start`."""
        return shift_real_time(start, QUARTER_HOUR)

    def is_time_in_period(self, start: datetime, end: datetime, check_time: datetime | None = None) -> bool:
        """Return whether `check_time` (default: the moment) falls in [start, end)."""
        return start <= (check_time or self.instant) < end

    def minutes_to_intervals(self, minutes: int) -> int:
        """Convert minutes to a number of intervals, rounded down."""
        return timedelta(minutes=minutes) // QUARTER_HOUR

    @property
    def _timezone(self) -> tzinfo | None:
        return self.instant.tzinfo


def midnight(moment: datetime, timezone: tzinfo | None, days: int = 0) -> datetime:
    """Return local midnight `days` after the day that contains the moment, across clock changes."""
    day = moment.astimezone(timezone).date() + timedelta(days=days)
    return datetime(day.year, day.month, day.day, tzinfo=timezone)
