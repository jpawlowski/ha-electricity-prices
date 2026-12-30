"""
An ordinary day of a house, learned from the hourly readings of its meters.

What a house consumes is what came in minus what went out: grid import, sun and discharged battery, less feed-in and
charging. Where a meter measures the house itself, that one counts.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, tzinfo
from math import inf
from statistics import fmean, median

from .model import HOUR, Problem, ProblemKind

type MeterReadings = Mapping[str, Mapping[datetime, float]]
"""
What each meter counted, in kWh, by the start of the hour in UTC.

An hour nobody knows is missing, and the first one after it holds all that was counted meanwhile.
"""

# An hour with less is no hour of a house that is lived in; a router and a fridge take more
_NOTHING_KWH = 0.01
# Meters count in steps and not at the same moment, so a little less than nothing is nothing
_NEGATIVE_KWH = -0.05
# From this share of the hours on, it is no coincidence
_NEGATIVE_SHARE = 0.03
_NOTHING_SHARE = 0.1
# A day tells something with most of its hours
_HOURS_OF_A_DAY = 18
_MIN_DAYS = 3
_GOOD_DAYS = 14
# An hour of the week needs so many readings to stand for itself
_MIN_READINGS = 3
# The share of the readings left out at each end: a day of baking for a party is not an ordinary one
_TRIM = 0.1
# An inverter that sleeps at night gives no readings. What it brings in its first hour then is little.
_ASLEEP_KWH = 0.5
# Longer than any night
_SILENT = timedelta(days=2)
# A device that is only offline, or broken and waiting for a new part, is mostly back by then
_GONE = timedelta(days=7)


@dataclass(frozen=True, slots=True)
class Meters:
    """The meters of a house, by their statistic IDs."""

    grid_import: tuple[str, ...] = ()
    grid_export: tuple[str, ...] = ()
    solar: tuple[str, ...] = ()
    battery_discharge: tuple[str, ...] = ()
    battery_charge: tuple[str, ...] = ()
    house: str | None = None
    """A meter of the consumption itself."""

    @property
    def all(self) -> frozenset[str]:
        """Return every meter."""
        flows = (self.grid_import, self.grid_export, self.solar, self.battery_discharge, self.battery_charge)
        return frozenset(meter for flow in flows for meter in flow) | ({self.house} if self.house else set())


@dataclass(frozen=True, slots=True)
class ConsumptionProfile:
    """What the house consumes in an ordinary hour, in kWh, by hour of the day and whether it is a weekend."""

    hours: Mapping[tuple[bool, int], float]
    problems: tuple[Problem, ...] = field(default=())

    def __bool__(self) -> bool:
        """Return whether anything is known."""
        return bool(self.hours)

    def at(self, moment: datetime, zone: tzinfo) -> float:
        """Return the consumption of the full hour that a moment lies in."""
        return self.hours[_slot(_full_hour(moment), zone)]


def build_consumption_profile(
    meters: Meters,
    readings: MeterReadings,
    zone: tzinfo,
    *,
    start: datetime,
    end: datetime,
    known_before: Collection[str] = (),
    has_battery: bool = False,
) -> ConsumptionProfile:
    """
    Return an ordinary day of the house.

    Args:
        meters: The meters of the house.
        readings: What they counted in the last weeks.
        zone: The time zone of the house, whose clock its people live by.
        start: The first hour of these weeks, in UTC.
        end: The end of these weeks, in UTC.
        known_before: The meters that had readings before these weeks, so that one without any at their beginning only
            paused and is not new.
        has_battery: Whether the house has a battery, which the meters should then know.

    Returns:
        The profile, without any hours where the readings do not tell enough.

    """
    lives = {
        meter: _MeterLife.of(known, end, is_new=meter not in known_before)
        for meter in sorted(meters.all)
        if (known := readings.get(meter))
    }
    problems = [Problem(ProblemKind.METER_WITHOUT_DATA, meter) for meter in sorted(meters.all) if meter not in lives]
    problems += [Problem(ProblemKind.METER_STOPPED, meter) for meter, life in lives.items() if life.is_silent]
    if has_battery and not (meters.battery_charge or meters.battery_discharge) and not meters.house:
        problems.append(Problem(ProblemKind.BATTERY_NOT_MEASURED))

    house = lives.get(meters.house) if meters.house else None
    hours = _usable(readings[meters.house]) if meters.house and house else {}
    obstacles: list[Problem] = []
    if house is None or house.is_silent or len(_measured_days(hours, zone)) < _MIN_DAYS:
        # A meter of the house that was added lately still has to learn, and one that stopped knows only the past
        obstacles = _find_obstacles(meters, readings)
        balance = {} if obstacles else _balance(meters, readings, lives, start, end)
        if not hours or len(_measured_days(balance, zone)) >= _MIN_DAYS:
            hours = balance

    problems += obstacles
    days = _measured_days(hours, zone)
    if len(days) < _MIN_DAYS:
        return ConsumptionProfile({}, tuple(problems if obstacles else [*problems, Problem(ProblemKind.TOO_FEW_DAYS)]))
    if len(days) < _GOOD_DAYS:
        problems.append(Problem(ProblemKind.FEW_DAYS))
    if _is_negative(hours.values()):
        problems.append(Problem(ProblemKind.NEGATIVE_CONSUMPTION))
    elif sum(value < _NOTHING_KWH for value in hours.values()) > _NOTHING_SHARE * len(hours):
        problems.append(Problem(ProblemKind.NO_CONSUMPTION_AT_TIMES))
    return ConsumptionProfile(_average(hours, zone), tuple(problems))


@dataclass(frozen=True, slots=True)
class _MeterLife:
    """From when until when a meter was there."""

    first: datetime | None
    """Its first reading, None if it was there before these weeks."""
    last: datetime
    is_silent: bool
    """Whether it has given nothing for longer than any night."""
    is_gone: bool
    """Whether that has gone on for so long that it is no pause any more."""

    @classmethod
    def of(cls, readings: Mapping[datetime, float], end: datetime, *, is_new: bool) -> _MeterLife:
        """Return the life that the readings of a meter tell of."""
        last = max(readings)
        silence = end - last
        return cls(min(readings) if is_new else None, last, silence > _SILENT, silence > _GONE)

    def is_before(self, hour: datetime) -> bool:
        """Return whether the meter was not there yet. In the hour before its first reading, it came."""
        return self.first is not None and hour < self.first - HOUR

    def is_after(self, hour: datetime) -> bool:
        """Return whether the meter was not there any more."""
        return self.is_gone and hour > self.last


def _find_obstacles(meters: Meters, readings: MeterReadings) -> list[Problem]:
    """
    Return why the consumption cannot be worked out from the flows.

    One meter for both directions is no obstacle alone: it counts what is left of both, which is all it takes. Beside
    another one for the way back, it may count the same energy as that one.
    """
    if not meters.grid_import:
        return [Problem(ProblemKind.NO_GRID_METER)]
    pairs = ((meters.grid_import, meters.grid_export), (meters.battery_discharge, meters.battery_charge))
    return [
        Problem(ProblemKind.METER_COUNTS_BOTH_WAYS, meter)
        for ways in pairs
        for way, back in (ways, ways[::-1])
        if any(readings.get(other) for other in back)
        for meter in way
        if _counts_both_ways(readings.get(meter) or {})
    ]


def _counts_both_ways(readings: Mapping[datetime, float]) -> bool:
    """Return whether a meter runs backwards on several days, and not only because somebody corrected it."""
    return len({hour.date() for hour, value in readings.items() if value < _NEGATIVE_KWH}) >= _MIN_DAYS


def _balance(
    meters: Meters, readings: MeterReadings, lives: Mapping[str, _MeterLife], start: datetime, end: datetime
) -> dict[datetime, float]:
    """
    Return what the house consumed in each hour that is known of every meter there was.

    Before its first reading and after its last, a meter brings nothing, because what it measures was not there. Where
    the others show that it was, these hours are unknown.
    """
    signs = (
        (meters.grid_import, 1),
        (meters.grid_export, -1),
        (meters.solar, 1),
        (meters.battery_discharge, 1),
        (meters.battery_charge, -1),
    )
    flows = [
        (meter, sign, _usable(readings[meter], may_sleep=ids not in (meters.grid_import, meters.grid_export)))
        for ids, sign in signs
        for meter in ids
        if meter in lives
    ]
    imports, exports = (lives.keys() & set(ids) for ids in (meters.grid_import, meters.grid_export))
    sources = lives.keys() & {*meters.solar, *meters.battery_discharge}
    hours: dict[datetime, float] = {}
    without: dict[tuple[str, bool], list[datetime]] = defaultdict(list)
    for number in range(int((end - start) / HOUR)):
        hour = start + number * HOUR
        absent = {meter for meter, life in lives.items() if life.is_before(hour) or life.is_after(hour)}
        if imports <= absent or any(hour not in known for meter, _, known in flows if meter not in absent):
            continue
        # With an own source but not yet a meter for feeding in, nobody knows how much of it left the house
        if (
            exports
            and exports <= absent
            and any(known.get(hour, 0) > _NOTHING_KWH for meter, _, known in flows if meter in sources)
        ):
            continue
        hours[hour] = sum(sign * known[hour] for meter, sign, known in flows if meter not in absent)
        for meter in absent & sources:
            without[meter, lives[meter].is_before(hour)].append(hour)
    # More went out than came in without it: the source was there, and only its meter was not
    unmeasured = [period for period in without.values() if _is_negative([hours[hour] for hour in period])]
    for hour in {hour for period in unmeasured for hour in period}:
        del hours[hour]
    return hours


def _is_negative(values: Collection[float]) -> bool:
    """Return whether less than nothing was consumed so often that it is no coincidence."""
    return sum(value < _NEGATIVE_KWH for value in values) > _NEGATIVE_SHARE * len(values)


def _usable(readings: Mapping[datetime, float], *, may_sleep: bool = False) -> dict[datetime, float]:
    """
    Return the readings that tell what was counted in their hour.

    One after a gap holds all that was counted during it. A device that may sleep brought nothing during a gap if little
    was counted once it was back. A single negative one corrects an earlier one; a meter with many counts both ways.
    """
    usable: dict[datetime, float] = {}
    before: datetime | None = None
    lowest = -inf if _counts_both_ways(readings) else _NEGATIVE_KWH
    for hour in sorted(readings):
        value = readings[hour]
        # The gap ends where this reading begins
        missing = before + HOUR if before else hour
        is_after_gap = missing < hour
        if is_after_gap and may_sleep and abs(value) <= _ASLEEP_KWH:
            while missing < hour:
                usable[missing] = 0.0
                missing += HOUR
            is_after_gap = False
        if value >= lowest and not is_after_gap:
            usable[hour] = value
        before = hour
    return usable


def _measured_days(hours: Iterable[datetime], zone: tzinfo) -> set[date]:
    """Return the days with readings for most of their hours."""
    counts: dict[date, int] = defaultdict(int)
    for hour in hours:
        counts[hour.astimezone(zone).date()] += 1
    return {day for day, count in counts.items() if count >= _HOURS_OF_A_DAY}


def _average(hours: Mapping[datetime, float], zone: tzinfo) -> dict[tuple[bool, int], float]:
    """Return the mean of each hour of the day, on working days and weekends, without what is out of the ordinary."""
    slots: dict[tuple[bool, int], list[float]] = defaultdict(list)
    both: dict[int, list[float]] = defaultdict(list)
    for moment, value in hours.items():
        slot = _slot(moment, zone)
        consumed = max(0.0, value)
        slots[slot].append(consumed)
        both[slot[1]].append(consumed)
    everything = _ordinary([value for values in both.values() for value in values])
    result = {}
    for weekend in (False, True):
        for hour in range(24):
            # Too few weekends yet: any day, and for an hour nobody measured yet the mean of all
            values = slots[weekend, hour] if len(slots[weekend, hour]) >= _MIN_READINGS else both[hour]
            result[weekend, hour] = _ordinary(values) if values else everything
    return result


def _ordinary(values: list[float]) -> float:
    """Return the mean without the highest and lowest values, or the median of a few."""
    if len(values) < 5:
        return median(values)
    left_out = max(1, round(len(values) * _TRIM))
    return fmean(sorted(values)[left_out:-left_out])


def _slot(hour: datetime, zone: tzinfo) -> tuple[bool, int]:
    """Return whether an hour is on a weekend, and which one of the day it is on the clock of the house."""
    local = hour.astimezone(zone)
    return local.weekday() >= 5, local.hour


def _full_hour(moment: datetime) -> datetime:
    """Return the start of the hour in UTC, as the readings have it, also where the clock is half an hour off."""
    return moment.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
