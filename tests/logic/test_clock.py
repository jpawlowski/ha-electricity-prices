"""Tests for the shifted clock and the moment a pass computes with."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.logic.clock import ElectricityPricesMoment, ElectricityPricesTimeShift
from custom_components.electricity_prices.logic.period_handlers.core import calculate_periods
from custom_components.electricity_prices.logic.period_handlers.types import ElectricityPricesPeriodConfig
from custom_components.electricity_prices.logic.time import as_utc

BERLIN = ZoneInfo("Europe/Berlin")


def _berlin(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=BERLIN)


@pytest.mark.parametrize(
    ("shift", "now", "shown"),
    [
        ({}, _berlin(2026, 12, 9, 8, 5), _berlin(2026, 12, 9, 8, 5)),
        ({"days": 7}, _berlin(2026, 12, 9, 8, 5), _berlin(2026, 12, 2, 8, 5)),
        # The clocks changed on 25 October: the time of day stays, the distance is an hour longer.
        ({"days": 7}, _berlin(2026, 10, 28, 8, 5), _berlin(2026, 10, 21, 8, 5)),
        ({"years": 1}, _berlin(2026, 12, 9, 8, 5), _berlin(2025, 12, 9, 8, 5)),
        ({"years": 4}, _berlin(2028, 2, 29, 8, 5), _berlin(2024, 2, 29, 8, 5)),
        ({"years": 1, "hours": 9, "minutes": 10}, _berlin(2026, 12, 9, 8, 5), _berlin(2025, 12, 8, 22, 55)),
    ],
)
def test_a_shift_keeps_the_time_of_day(shift: dict[str, int], now: datetime, shown: datetime) -> None:
    """Days and years move the date, hours and minutes come on top."""
    assert ElectricityPricesTimeShift(**shift).resolve(now) == shown


def test_a_date_the_other_year_does_not_have_is_not_replaced() -> None:
    """A comparison with 28 February or 1 March would be one with the wrong day."""
    assert ElectricityPricesTimeShift(years=1).resolve(_berlin(2028, 2, 29, 12)) is None


def test_a_time_skipped_by_the_clock_change_becomes_one_that_exists() -> None:
    """02:30 did not exist on 29 March 2026; the result has to be a real time of that day."""
    shown = ElectricityPricesTimeShift(days=7).resolve(_berlin(2026, 4, 5, 2, 30))

    assert shown is not None
    assert shown.isoformat() == "2026-03-29T03:30:00+02:00"


def test_a_shift_into_the_future_is_refused() -> None:
    """There are no prices to show there."""
    with pytest.raises(ValueError, match="look back"):
        ElectricityPricesTimeShift(days=-1)


def test_the_moment_answers_in_the_timezone_of_the_channel() -> None:
    """Days and interval times are local, whatever timezone the data arrives in."""
    moment = ElectricityPricesMoment(_berlin(2026, 10, 25, 12))

    assert moment.start_of_local_day() == _berlin(2026, 10, 25)
    assert moment.start_of_local_day(datetime(2026, 10, 25, 23, 30, tzinfo=UTC)) == _berlin(2026, 10, 26)
    assert (
        moment.get_interval_time({"startsAt": "2026-10-24T22:00:00+00:00"}).isoformat() == "2026-10-25T00:00:00+02:00"
    )
    assert moment.get_interval_time({}) is None
    assert moment.minutes_to_intervals(44) == 2
    assert moment.is_time_in_period(_berlin(2026, 10, 25, 12), _berlin(2026, 10, 25, 13))
    assert not moment.is_time_in_period(_berlin(2026, 10, 25, 11), _berlin(2026, 10, 25, 12))


def test_the_interval_before_the_clocks_go_back_is_a_quarter_hour_long() -> None:
    """Wall clock arithmetic would end the first 02:45 an hour late."""
    start = _berlin(2026, 10, 25, 2, 45)
    end = ElectricityPricesMoment(start).get_interval_end(start)

    assert as_utc(end) - as_utc(start) == timedelta(minutes=15)


def test_a_moment_needs_a_timezone() -> None:
    """Without one there is no day to compute with."""
    with pytest.raises(ValueError, match="timezone"):
        ElectricityPricesMoment(datetime(2026, 12, 9))


def test_the_period_computation_runs_on_a_moment(prices_2026_12_06: list[dict]) -> None:
    """The moment is all the computation needs from the clock; it finds the evening peak of a real day."""
    result = calculate_periods(
        prices_2026_12_06,
        config=ElectricityPricesPeriodConfig(
            reverse_sort=True, flex=0.2, min_distance_from_avg=5, min_period_length=30
        ),
        time=ElectricityPricesMoment(_berlin(2026, 12, 6, 12)),
    )

    assert [(period["start"], period["end"]) for period in result["periods"]] == [
        (_berlin(2026, 12, 6, 16, 45), _berlin(2026, 12, 6, 19, 15)),
        (_berlin(2026, 12, 6, 19, 45), _berlin(2026, 12, 6, 20, 30)),
    ]
