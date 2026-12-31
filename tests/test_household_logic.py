"""What a house consumes and what its sun brings, worked out from readings and forecasts."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.logic.household import (
    Meters,
    Origin,
    Problem,
    ProblemKind as Kind,
    SolarForecast,
    build_consumption_profile,
    build_household,
    combine_forecasts,
    parse_forecast,
    quarter_hours_between,
)
from custom_components.electricity_prices.logic.household.consumption import ConsumptionProfile

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
HOUR = timedelta(hours=1)
# Four weeks that end on a Monday, without a clock change
END = datetime(2026, 12, 7, tzinfo=BERLIN).astimezone(UTC)
START = END - timedelta(weeks=4)
GRID = Meters(grid_import=("grid",))
FULL = Meters(
    grid_import=("grid", "grid_night"),
    grid_export=("export",),
    solar=("sun",),
    battery_discharge=("out",),
    battery_charge=("in",),
)

type Reading = Callable[[datetime], float | None]


def _hours(start: datetime = START, end: datetime = END) -> list[datetime]:
    return [start + number * HOUR for number in range(int((end - start) / HOUR))]


def _read(reading: Reading, start: datetime = START, end: datetime = END) -> dict[datetime, float]:
    """Return what a meter counts, given for each hour on the clock of the house; None is a gap."""
    return {hour: value for hour in _hours(start, end) if (value := reading(hour.astimezone(BERLIN))) is not None}


def _ordinary(local: datetime) -> float:
    """A house that uses more in the evening, and more at noon on weekends."""
    if 18 <= local.hour < 22:
        return 1.2
    return 0.9 if local.weekday() >= 5 and local.hour == 12 else 0.3


def _learn(
    meters: Meters,
    readings: dict[str, dict[datetime, float]],
    zone: ZoneInfo,
    *,
    known_before: tuple[str, ...] = (),
    has_battery: bool = False,
) -> ConsumptionProfile:
    """Learn from the four weeks that end with the last reading of any meter."""
    end = max((hour + HOUR for known in readings.values() for hour in known), default=END)
    return build_consumption_profile(
        meters,
        readings,
        zone,
        start=end - timedelta(weeks=4),
        end=end,
        known_before=known_before,
        has_battery=has_battery,
    )


def _at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=BERLIN)


def _kinds(problems: tuple[Problem, ...]) -> list[Kind]:
    return [problem.kind for problem in problems]


def test_an_ordinary_day_tells_working_days_and_weekends_apart() -> None:
    profile = _learn(GRID, {"grid": _read(_ordinary)}, BERLIN)

    assert profile.problems == ()
    assert profile.at(_at(9, 19, 45), BERLIN) == pytest.approx(1.2)
    assert profile.at(_at(9, 12), BERLIN) == pytest.approx(0.3)
    assert profile.at(_at(12, 12), BERLIN) == pytest.approx(0.9)


def test_the_house_is_what_comes_in_less_what_goes_out() -> None:
    """Several meters of a kind add up, and charging the battery is no consumption."""
    readings = {
        "grid": _read(lambda _: 0.5),
        "grid_night": _read(lambda _: 0.25),
        "export": _read(lambda _: 0.4),
        "sun": _read(lambda _: 1.0),
        "out": _read(lambda _: 0.15),
        "in": _read(lambda _: 0.6),
    }

    profile = _learn(FULL, readings, BERLIN, has_battery=True)

    assert profile.problems == ()
    assert profile.at(_at(9, 12), BERLIN) == pytest.approx(0.9)


def test_a_meter_of_the_house_itself_counts() -> None:
    meters = Meters(grid_import=("grid",), house="house")
    readings = {"grid": _read(lambda _: 9.0), "house": _read(_ordinary)}

    profile = _learn(meters, readings, BERLIN)

    assert profile.at(_at(9, 12), BERLIN) == pytest.approx(0.3)


def test_a_new_meter_of_the_house_waits_until_it_knows_enough() -> None:
    meters = Meters(grid_import=("grid",), house="house")
    readings = {"grid": _read(lambda _: 0.4), "house": _read(lambda _: 9.0, END - timedelta(days=1))}

    profile = _learn(meters, readings, BERLIN)

    assert profile.at(_at(9, 12), BERLIN) == pytest.approx(0.4)


def test_a_party_does_not_change_an_ordinary_day() -> None:
    def reading(local: datetime) -> float:
        return 12.0 if (local.month, local.day) in {(11, 11), (11, 25)} else _ordinary(local)

    profile = _learn(GRID, {"grid": _read(reading)}, BERLIN)

    assert profile.at(_at(9, 12), BERLIN) == pytest.approx(0.3)


def test_the_reading_after_a_gap_is_left_out() -> None:
    """It holds everything that was counted while Home Assistant was off."""

    def reading(local: datetime) -> float | None:
        if local.hour in (3, 4, 5):
            return None
        return 1.2 if local.hour == 6 else 0.3

    profile = _learn(GRID, {"grid": _read(reading)}, BERLIN)

    # Nobody ever measured these hours, so they are like the others
    assert [profile.at(_at(9, hour), BERLIN) for hour in (3, 6, 7)] == pytest.approx([0.3] * 3)


def test_a_correction_says_nothing_about_its_hour() -> None:
    """A meter that counts backwards was set right, and the hour after it is as good as any."""

    def reading(local: datetime) -> float:
        return -40.0 if local.hour == 5 and local.day in (18, 25) else _ordinary(local)

    profile = _learn(GRID, {"grid": _read(reading)}, BERLIN)

    assert profile.problems == ()
    assert [profile.at(_at(9, hour), BERLIN) for hour in (5, 6)] == pytest.approx([0.3, 0.3])


def test_an_inverter_that_sleeps_at_night_brings_nothing_then() -> None:
    def sun(local: datetime) -> float | None:
        return (0.1 if local.hour == 8 else 1.0) if 8 <= local.hour < 16 else None

    meters = Meters(grid_import=("grid",), solar=("sun",))
    readings = {"grid": _read(lambda _: 0.3), "sun": _read(sun)}

    profile = _learn(meters, readings, BERLIN)

    assert [profile.at(_at(9, hour), BERLIN) for hour in (2, 8, 12, 20)] == pytest.approx([0.3, 0.4, 1.3, 0.3])


def test_an_inverter_that_was_away_by_day_makes_these_hours_unknown() -> None:
    """What it brought meanwhile comes with its first reading and belongs to no hour."""

    def sun(local: datetime) -> float | None:
        if (local.month, local.day) == (11, 18) and local.hour in (11, 12):
            return None
        return 3.0 if (local.month, local.day, local.hour) == (11, 18, 13) else 1.0

    meters = Meters(grid_import=("grid",), solar=("sun",))

    profile = _learn(meters, {"grid": _read(lambda _: 0.0), "sun": _read(sun)}, BERLIN)

    assert [profile.at(_at(9, hour), BERLIN) for hour in (11, 12, 13)] == pytest.approx([1.0] * 3)


def _sunny(local: datetime) -> float:
    return 1.5 if 9 <= local.hour < 15 else 0.0


SUN = Meters(grid_import=("grid",), grid_export=("export",), solar=("sun",))


def test_a_new_solar_system_leaves_the_weeks_before() -> None:
    """Until then, the house consumed what came from the grid."""
    added = END - timedelta(days=2)
    readings = {
        "grid": {**_read(_ordinary), **_read(lambda local: 0.0 if _sunny(local) else _ordinary(local), added)},
        "export": _read(lambda local: max(0.0, _sunny(local) - _ordinary(local)), added),
        "sun": _read(_sunny, added),
    }

    profile = _learn(SUN, readings, BERLIN)

    assert profile.problems == ()
    assert [profile.at(_at(9, hour), BERLIN) for hour in (3, 12, 19)] == pytest.approx([0.3, 0.3, 1.2])
    assert profile.at(_at(12, 12), BERLIN) == pytest.approx(0.9)


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        pytest.param(1, [], id="a-day"),
        pytest.param(4, [Problem(Kind.METER_STOPPED, "sun")], id="a-pause"),
        pytest.param(25, [Problem(Kind.METER_STOPPED, "sun")], id="for-good"),
    ],
)
def test_a_meter_that_stopped_is_named_and_leaves_the_other_weeks(days: int, expected: list[Problem]) -> None:
    stopped = END - timedelta(days=days)
    readings = {
        "grid": {**_read(lambda local: 0.0 if _sunny(local) else 0.4), **_read(lambda _: 0.4, stopped)},
        "sun": _read(lambda local: 0.4 if _sunny(local) else 0.0, end=stopped),
    }

    profile = _learn(Meters(grid_import=("grid",), solar=("sun",)), readings, BERLIN)

    assert list(profile.problems) == expected
    assert list(profile.hours.values()) == pytest.approx([0.4] * 48)


def test_a_pause_is_not_taken_for_no_sun() -> None:
    """Only the meter of the inverter is away for the last days, and the house still lives on its sun."""
    stopped = END - timedelta(days=6)
    readings = {
        "grid": _read(lambda local: 0.0 if _sunny(local) else 0.4),
        "sun": _read(lambda local: 0.4 if _sunny(local) else 0.0, end=stopped),
    }
    meters = Meters(grid_import=("grid",), solar=("sun",))

    profile = _learn(meters, readings, BERLIN)
    assert list(profile.hours.values()) == pytest.approx([0.4] * 48)

    # The same at the beginning of the four weeks, for a meter that is not new
    readings["sun"] = _read(lambda local: 0.4 if _sunny(local) else 0.0, END - timedelta(days=8))
    profile = _learn(meters, readings, BERLIN, known_before=("sun",))
    assert list(profile.hours.values()) == pytest.approx([0.4] * 48)
    assert _kinds(profile.problems) == [Kind.FEW_DAYS]


@pytest.mark.parametrize("late", ["sun", "export"])
def test_only_the_meter_was_missing_if_the_others_show_it(late: str) -> None:
    """The house fed in without a meter of its sun, or had sun without a meter for what it fed in."""
    readings = {
        "grid": _read(lambda local: 0.0 if _sunny(local) else 0.4),
        "export": _read(lambda local: 1.1 if _sunny(local) else 0.0),
        "sun": _read(_sunny),
    }
    added = END - timedelta(days=8)
    readings[late] = {hour: value for hour, value in readings[late].items() if hour >= added}

    profile = _learn(SUN, readings, BERLIN)

    assert _kinds(profile.problems) in ([Kind.FEW_DAYS], [])
    assert list(profile.hours.values()) == pytest.approx([0.4] * 48)


def test_a_new_meter_of_the_grid_takes_over() -> None:
    changed = END - timedelta(days=10)
    readings = {"old": _read(_ordinary, end=changed), "new": _read(_ordinary, changed + HOUR)}

    profile = _learn(Meters(grid_import=("old", "new")), readings, BERLIN)

    assert profile.problems == (Problem(Kind.METER_STOPPED, "old"),)
    assert profile.at(_at(9, 19), BERLIN) == pytest.approx(1.2)


def test_a_meter_of_the_house_that_stopped_gives_way_to_the_others() -> None:
    meters = Meters(grid_import=("grid",), house="house")
    readings = {"grid": _read(lambda _: 0.4), "house": _read(lambda _: 9.0, end=END - timedelta(days=10))}

    profile = _learn(meters, readings, BERLIN)

    assert profile.problems == (Problem(Kind.METER_STOPPED, "house"),)
    assert profile.at(_at(9, 12), BERLIN) == pytest.approx(0.4)


def test_one_meter_for_both_directions_of_the_grid_is_enough() -> None:
    """It runs backwards while the house feeds in, and so counts what is left of both."""
    readings = {"grid": _read(lambda local: _ordinary(local) - _sunny(local)), "sun": _read(_sunny)}

    profile = _learn(Meters(grid_import=("grid",), solar=("sun",)), readings, BERLIN)

    assert profile.problems == ()
    assert [profile.at(_at(9, hour), BERLIN) for hour in (3, 12, 19)] == pytest.approx([0.3, 0.3, 1.2])


def test_one_meter_for_both_directions_on_few_sunny_days_is_noticed_as_well() -> None:
    def sun(local: datetime) -> float:
        return _sunny(local) if local.day in (10, 16, 24) and local.hour == 12 else 0.0

    readings = {"grid": _read(lambda local: 0.3 - sun(local)), "sun": _read(sun), "export": _read(sun)}

    profile = _learn(SUN, readings, BERLIN)

    assert profile.problems == (Problem(Kind.METER_COUNTS_BOTH_WAYS, "grid"),)


def test_a_meter_for_both_directions_beside_another_is_named_and_not_used() -> None:
    """What was fed in would count twice."""
    readings = {
        "grid": _read(lambda local: _ordinary(local) - _sunny(local)),
        "export": _read(lambda local: max(0.0, _sunny(local) - _ordinary(local))),
        "sun": _read(_sunny),
    }

    profile = _learn(SUN, readings, BERLIN)

    assert not profile
    assert profile.problems == (Problem(Kind.METER_COUNTS_BOTH_WAYS, "grid"),)


def test_an_inverter_that_takes_a_little_at_night_is_no_gap() -> None:
    readings = {"grid": _read(lambda _: 0.4), "sun": _read(lambda local: _sunny(local) or -0.01)}

    profile = _learn(Meters(grid_import=("grid",), solar=("sun",)), readings, BERLIN)

    assert profile.at(_at(9, 3), BERLIN) == pytest.approx(0.39)


def test_the_clock_change_moves_no_hour() -> None:
    """The evening stays the evening, and the hour that comes twice counts twice."""
    end = datetime(2026, 11, 8, tzinfo=BERLIN).astimezone(UTC)
    readings = {"grid": _read(_ordinary, end - timedelta(weeks=4), end)}

    profile = _learn(GRID, readings, BERLIN)

    assert [profile.at(_at(9, hour), BERLIN) for hour in (2, 17, 18, 21, 22)] == pytest.approx(
        [0.3, 0.3, 1.2, 1.2, 0.3]
    )


def test_a_day_with_a_clock_change_has_its_real_quarter_hours() -> None:
    profile = _learn(GRID, {"grid": _read(_ordinary)}, BERLIN)
    lengths = {
        day: len(quarter_hours_between(start, start + timedelta(days=1)))
        for day in ((2027, 3, 28), (2027, 10, 31))
        if (start := datetime(*day, tzinfo=BERLIN))
    }
    assert list(lengths.values()) == [92, 100]

    starts = quarter_hours_between(datetime(2027, 3, 28, tzinfo=BERLIN), datetime(2027, 3, 29, tzinfo=BERLIN))
    house = build_household(starts, BERLIN, profile=profile)

    evening = [
        start.astimezone(BERLIN).hour for start, kwh in zip(starts, house.consumption.kwh, strict=True) if kwh > 0.25
    ]
    assert set(evening) == {18, 19, 20, 21}


def test_a_time_zone_half_an_hour_off_keeps_to_the_readings() -> None:
    zone = ZoneInfo("Asia/Kolkata")
    readings = {hour: float(hour.astimezone(zone).hour) for hour in _hours()}

    profile = _learn(GRID, {"grid": readings}, zone)

    # The reading that starts at 10:30 holds 11:15 as well
    assert profile.at(datetime(2026, 12, 9, 11, 15, tzinfo=zone), zone) == pytest.approx(10.0)


@pytest.mark.parametrize(
    ("meters", "readings", "has_battery", "expected", "is_known"),
    [
        pytest.param(
            Meters(solar=("sun",)), {"sun": _read(lambda _: 1.0)}, False, [Kind.NO_GRID_METER], False, id="grid"
        ),
        pytest.param(GRID, {}, False, [Kind.METER_WITHOUT_DATA, Kind.TOO_FEW_DAYS], False, id="no-statistics"),
        pytest.param(
            GRID, {"grid": _read(_ordinary, END - timedelta(days=2))}, False, [Kind.TOO_FEW_DAYS], False, id="two-days"
        ),
        pytest.param(
            GRID, {"grid": _read(_ordinary, END - timedelta(days=6))}, False, [Kind.FEW_DAYS], True, id="six-days"
        ),
        pytest.param(GRID, {"grid": _read(_ordinary)}, True, [Kind.BATTERY_NOT_MEASURED], True, id="battery"),
        pytest.param(
            Meters(grid_import=("grid",), grid_export=("export",)),
            {"grid": _read(lambda _: 0.1), "export": _read(lambda local: 2.0 if local.hour == 12 else 0.0)},
            False,
            [Kind.NEGATIVE_CONSUMPTION],
            True,
            id="sun-that-is-not-measured",
        ),
        pytest.param(
            GRID,
            {"grid": _read(lambda local: 0.0 if local.hour < 6 else 0.5)},
            False,
            [Kind.NO_CONSUMPTION_AT_TIMES],
            True,
            id="battery-nobody-knows-of",
        ),
        pytest.param(
            FULL,
            {"grid": _read(_ordinary)},
            True,
            [Kind.METER_WITHOUT_DATA] * 5,
            True,
            id="meters-without-data",
        ),
    ],
)
def test_what_is_missing_or_implausible_is_named(
    meters: Meters,
    readings: dict[str, dict[datetime, float]],
    has_battery: bool,
    expected: list[Kind],
    is_known: bool,
) -> None:
    profile = _learn(meters, readings, BERLIN, has_battery=has_battery)

    assert _kinds(profile.problems) == expected
    assert bool(profile) is is_known
    assert all(value >= 0 for value in profile.hours.values())


def test_without_weekends_any_day_stands_in() -> None:
    start = datetime(2026, 11, 30, tzinfo=BERLIN).astimezone(UTC)

    profile = _learn(GRID, {"grid": _read(_ordinary, start, start + timedelta(days=5))}, BERLIN)

    assert profile.at(_at(12, 19), BERLIN) == pytest.approx(1.2)


def _forecast(day: int, watt_hours: dict[int, float]) -> SolarForecast:
    forecast = parse_forecast({_at(day, hour).isoformat(): value for hour, value in watt_hours.items()}, BERLIN)
    assert forecast is not None
    return forecast


def test_the_sun_rises_within_the_hours_and_keeps_their_energy() -> None:
    hours = {9: 200, 10: 800, 11: 1600, 12: 1800, 13: 1200, 14: 300}
    starts = quarter_hours_between(_at(9, 0), _at(10, 0))

    sun = combine_forecasts([_forecast(9, hours)], starts).kwh

    by_hour = {hour: sun[hour * 4 : hour * 4 + 4] for hour in hours}
    assert {hour: sum(values) * 1000 for hour, values in by_hour.items()} == pytest.approx(hours)
    assert all(earlier < later for hour in (9, 10, 11) for earlier, later in pairwise(by_hour[hour]))
    assert all(earlier > later for hour in (13, 14) for earlier, later in pairwise(by_hour[hour]))
    assert min(sun) >= 0
    assert sum(sun[:36]) == sum(sun[60:]) == 0


def test_several_forecasts_add_up_and_the_first_to_end_counts() -> None:
    starts = quarter_hours_between(_at(9, 0), _at(11, 0))
    longer = {_at(9, 12).isoformat(): 1000, _at(10, 12).isoformat(): 500}
    forecast = parse_forecast(longer, BERLIN)
    assert forecast is not None

    outlook = combine_forecasts([_forecast(9, {12: 600}), forecast], starts)

    assert sum(outlook.kwh[:96]) == pytest.approx(1.6)
    assert sum(outlook.kwh[96:]) == pytest.approx(0.5)
    assert outlook.known_until == _at(10, 0)


def test_forecasts_come_in_other_forms_as_well() -> None:
    """Half hours, a sunrise in the middle of one, timestamps without a zone or in UTC, and what makes no sense."""
    forecast = parse_forecast(
        {
            "2026-12-09T08:10:00+01:00": 50,
            "2026-12-09T08:30:00": 100,
            "2026-12-09T08:00:00Z": 200,
            "2026-12-09T09:30:00+01:00": -5,
            "yesterday": 100,
        },
        BERLIN,
    )
    assert forecast is not None
    starts = quarter_hours_between(_at(9, 8), _at(9, 11))

    sun = combine_forecasts([forecast], starts).kwh

    assert sum(sun[:2]) == pytest.approx(0.05)
    assert sum(sun[2:4]) == pytest.approx(0.1)
    assert sum(sun[4:6]) == pytest.approx(0.2)
    assert sum(sun[6:]) == 0
    assert parse_forecast({"yesterday": 1}, BERLIN) is None


def test_the_outlook_says_where_its_parts_come_from() -> None:
    starts = quarter_hours_between(_at(9, 13, 7), _at(11, 0))
    assert starts[0] == _at(9, 13)
    profile = _learn(GRID, {"grid": _read(_ordinary)}, BERLIN)

    nothing = build_household(starts, BERLIN)
    fixed = build_household(starts, BERLIN, fixed_consumption_w=400)
    known = build_household(
        starts, BERLIN, profile=profile, fixed_consumption_w=400, forecasts=[_forecast(9, {12: 700, 13: 900})]
    )

    assert (nothing.consumption.origin, nothing.sun.origin) == (Origin.NOTHING, Origin.NOTHING)
    assert set(nothing.consumption.kwh + nothing.sun.kwh) == {0.0}
    assert (fixed.consumption.origin, set(fixed.consumption.kwh)) == (Origin.FIXED, {0.1})
    assert (known.consumption.origin, known.sun.origin) == (Origin.MEASURED, Origin.FORECAST)
    assert known.consumption.kwh[0] == pytest.approx(0.075)
    # The hour before is over
    assert sum(known.sun.kwh) == pytest.approx(0.9)
    assert _kinds(known.problems) == [Kind.FORECAST_ENDS_EARLY]
    assert known.sun_known_until == _at(10, 0)
