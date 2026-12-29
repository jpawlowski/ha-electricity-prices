"""What the actions get to search in, whatever the length of the prices."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.service_actions.helpers import async_fetch_service_intervals

BERLIN = ZoneInfo("Europe/Berlin")
HOURLY_DAY = datetime(2025, 9, 1, tzinfo=BERLIN)


def _coordinator(starts: list[datetime]) -> Any:
    """Return a coordinator whose pool holds a price for each start, numbered in their order."""
    stored = [{"startsAt": start.isoformat(), "total": float(number)} for number, start in enumerate(starts)]

    async def get_intervals(start: datetime, end: datetime) -> tuple[list[dict[str, Any]], bool]:
        within = (start.timestamp(), end.timestamp())
        return [
            each for each in stored if within[0] <= datetime.fromisoformat(each["startsAt"]).timestamp() < within[1]
        ], False

    return SimpleNamespace(async_get_intervals=get_intervals, data={}, price_forecast=[])


async def _fetch(starts: list[datetime], start: datetime, end: datetime, **options: Any) -> list[tuple[str, float]]:
    intervals, fetch_ok = await async_fetch_service_intervals(
        _coordinator(starts), start_time=start, end_time=end, service_label="test", **options
    )
    assert fetch_ok
    return [(each["startsAt"][11:16], each["total"]) for each in intervals]


@pytest.mark.unit
async def test_hourly_prices_are_searched_as_quarter_hours() -> None:
    """Each counted as a quarter hour, so two hours were eight pieces of eight different hours."""
    hours = [HOURLY_DAY + timedelta(hours=hour) for hour in range(24)]

    found = await _fetch(hours, HOURLY_DAY + timedelta(hours=8, minutes=30), HOURLY_DAY + timedelta(hours=10))

    assert found == [("08:30", 8.0), ("08:45", 8.0), ("09:00", 9.0), ("09:15", 9.0), ("09:30", 9.0), ("09:45", 9.0)]


@pytest.mark.unit
async def test_get_price_keeps_hourly_prices() -> None:
    hours = [HOURLY_DAY + timedelta(hours=hour) for hour in range(3)]

    found = await _fetch(hours, HOURLY_DAY, HOURLY_DAY + timedelta(hours=2), quarter_hours=False)

    assert found == [("00:00", 0.0), ("01:00", 1.0)]


@pytest.mark.unit
@pytest.mark.parametrize("day", [HOURLY_DAY, datetime(2026, 1, 5, tzinfo=BERLIN)])
async def test_quarter_hours_stay_as_they_are(day: datetime) -> None:
    """Also those of a source that had them before October 2025."""
    quarters = [day + timedelta(minutes=15 * quarter) for quarter in range(8)]

    found = await _fetch(quarters, day, day + timedelta(hours=1))

    assert found == [("00:00", 0.0), ("00:15", 1.0), ("00:30", 2.0), ("00:45", 3.0)]


@pytest.mark.unit
async def test_a_range_within_the_repeated_hour_is_not_empty() -> None:
    first = datetime(2026, 10, 25, 0, 0, tzinfo=ZoneInfo("UTC"))
    quarters = [(first + timedelta(minutes=15 * quarter)).astimezone(BERLIN) for quarter in range(8)]

    found = await _fetch(
        quarters,
        datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN),
        datetime(2026, 10, 25, 2, 15, fold=1, tzinfo=BERLIN),
    )

    assert found == [("02:30", 2.0), ("02:45", 3.0), ("02:00", 4.0)]
