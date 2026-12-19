"""What a price source delivers becomes the quarter hours the pool stores."""

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.electricity_prices.api import ElectricityPricesInterval
from custom_components.electricity_prices.coordinator.interval_pool.conversion import to_pool_intervals


def _interval(start: datetime, length: timedelta, level: str | None = None) -> ElectricityPricesInterval:
    return ElectricityPricesInterval(start=start, end=start + length, total=0.3, energy=0.2, tax=0.1, level=level)


@pytest.mark.unit
def test_an_hour_becomes_four_quarter_hours_on_the_homes_clock() -> None:
    """Hourly prices of a source without quarter hours are split, with the home's offset in the start."""
    stored = to_pool_intervals(
        [_interval(datetime(2026, 12, 14, 11, 0, tzinfo=UTC), timedelta(hours=1))], "Europe/Berlin"
    )

    assert [interval["startsAt"] for interval in stored] == [
        f"2026-12-14T12:{minute}:00+01:00" for minute in ("00", "15", "30", "45")
    ]
    assert {interval["total"] for interval in stored} == {0.3}


@pytest.mark.unit
def test_an_hour_before_the_quarter_hours_stays_an_hour() -> None:
    """Before October 2025 the pool holds hours."""
    stored = to_pool_intervals(
        [_interval(datetime(2025, 9, 1, 10, 0, tzinfo=UTC), timedelta(hours=1))], "Europe/Berlin"
    )

    assert [interval["startsAt"] for interval in stored] == ["2025-09-01T12:00:00+02:00"]


@pytest.mark.unit
def test_the_repeated_hour_keeps_both_copies() -> None:
    """When the clocks go back, 02:00 is stored once per offset."""
    start = datetime(2026, 10, 25, 0, 0, tzinfo=UTC)
    stored = to_pool_intervals([_interval(start, timedelta(hours=2))], "Europe/Berlin")

    assert [interval["startsAt"] for interval in stored][::4] == [
        "2026-10-25T02:00:00+02:00",
        "2026-10-25T02:00:00+01:00",
    ]


@pytest.mark.unit
def test_the_level_is_left_out_where_the_source_has_none() -> None:
    """A missing level is a missing key, so it can be told from one the source sent."""
    start = datetime(2026, 12, 14, 11, 0, tzinfo=UTC)
    quarter = timedelta(minutes=15)

    [without], [with_level] = (
        to_pool_intervals([_interval(start, quarter, level)], "UTC") for level in (None, "CHEAP")
    )

    assert "level" not in without
    assert with_level["level"] == "CHEAP"
