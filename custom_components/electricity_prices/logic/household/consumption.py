"""
An ordinary day of a house, learned from the hourly readings of its meters.

What a house consumes is what came in minus what went out: grid import, sun and discharged battery, less feed-in and
charging. Where a meter measures the house itself, that one counts.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, tzinfo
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
    meters: Meters, readings: MeterReadings, zone: tzinfo, *, has_battery: bool = False
) -> ConsumptionProfile:
    """
    Return an ordinary day of the house.

    Args:
        meters: The meters of the house.
        readings: What they counted in the last weeks.
        zone: The time zone of the house, whose clock its people live by.
        has_battery: Whether the house has a battery, which the meters should then know.

    Returns:
        The profile, without any hours where the readings do not tell enough.

    """
    problems = [
        Problem(ProblemKind.METER_WITHOUT_DATA, meter) for meter in sorted(meters.all) if not readings.get(meter)
    ]
    if has_battery and not (meters.battery_charge or meters.battery_discharge) and not meters.house:
        problems.append(Problem(ProblemKind.BATTERY_NOT_MEASURED))

    hours: dict[datetime, float] = {}
    if meters.house:
        hours = _usable(readings.get(meters.house) or {})
    if len(_measured_days(hours, zone)) < _MIN_DAYS:
        # A meter of the house that was added lately still has to learn
        if not meters.grid_import:
            return ConsumptionProfile({}, (*problems, Problem(ProblemKind.NO_GRID_METER)))
        hours = _balance(meters, readings)

    days = _measured_days(hours, zone)
    if len(days) < _MIN_DAYS:
        return ConsumptionProfile({}, (*problems, Problem(ProblemKind.TOO_FEW_DAYS)))
    if len(days) < _GOOD_DAYS:
        problems.append(Problem(ProblemKind.FEW_DAYS))
    if sum(value < _NEGATIVE_KWH for value in hours.values()) > _NEGATIVE_SHARE * len(hours):
        problems.append(Problem(ProblemKind.NEGATIVE_CONSUMPTION))
    elif sum(value < _NOTHING_KWH for value in hours.values()) > _NOTHING_SHARE * len(hours):
        problems.append(Problem(ProblemKind.NO_CONSUMPTION_AT_TIMES))
    return ConsumptionProfile(_average(hours, zone), tuple(problems))


def _balance(meters: Meters, readings: MeterReadings) -> dict[datetime, float]:
    """
    Return what the house consumed in each hour that every meter tells of.

    A meter without any reading is left out, or nothing would be known because of one that was removed long ago.
    """
    signs = (
        (meters.grid_import, 1, False),
        (meters.grid_export, -1, False),
        (meters.solar, 1, True),
        (meters.battery_discharge, 1, True),
        (meters.battery_charge, -1, True),
    )
    flows = [
        (_usable(known, may_sleep=may_sleep), sign)
        for ids, sign, may_sleep in signs
        for meter in ids
        if (known := readings.get(meter))
    ]
    if not any(readings.get(meter) for meter in meters.grid_import):
        return {}
    shared = set.intersection(*(set(known) for known, _ in flows))
    return {hour: sum(sign * known[hour] for known, sign in flows) for hour in sorted(shared)}


def _usable(readings: Mapping[datetime, float], *, may_sleep: bool = False) -> dict[datetime, float]:
    """
    Return the readings that tell what was counted in their hour.

    One after a gap holds all that was counted during it, and a negative one corrects an earlier one. A device that may
    sleep brought nothing during a gap if little was counted once it was back.
    """
    usable: dict[datetime, float] = {}
    before: datetime | None = None
    for hour in sorted(readings):
        value = readings[hour]
        # The gap ends where this reading begins
        missing = before + HOUR if before else hour
        is_after_gap = missing < hour
        if is_after_gap and may_sleep and 0 <= value <= _ASLEEP_KWH:
            while missing < hour:
                usable[missing] = 0.0
                missing += HOUR
            is_after_gap = False
        if value >= 0 and not is_after_gap:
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
