"""Averaged hours in the night the clocks go back."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.coordinator.core import ElectricityPricesDataUpdateCoordinator

BERLIN = ZoneInfo("Europe/Berlin")
MIDNIGHT = datetime(2026, 10, 24, 22, tzinfo=UTC)


def _within(intervals: list[dict[str, Any]], start: datetime, end: datetime) -> list[dict[str, Any]]:
    bounds = (start.timestamp(), end.timestamp())
    return [each for each in intervals if bounds[0] <= datetime.fromisoformat(each["startsAt"]).timestamp() < bounds[1]]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("start", "quarters"),
    [
        pytest.param(datetime(2026, 10, 25, 1, tzinfo=BERLIN), 8, id="from the hour before"),
        pytest.param(datetime(2026, 10, 25, 1, 45, tzinfo=BERLIN), 5, id="from within that hour"),
        pytest.param(datetime(2026, 10, 25, 2, tzinfo=BERLIN), 4, id="only the first of the two hours"),
    ],
)
async def test_a_range_up_to_the_second_two_o_clock_has_the_first(start: datetime, quarters: int) -> None:
    """The end was rounded up by the clock on the wall, which went back an hour instead."""
    stored = [
        {"startsAt": (MIDNIGHT + timedelta(minutes=15 * index)).astimezone(BERLIN).isoformat()} for index in range(24)
    ]

    async def get_intervals(first: datetime, last: datetime, **_: Any) -> tuple[list[dict[str, Any]], bool]:
        return _within(stored, first, last), False

    pool = SimpleNamespace(
        get_intervals=get_intervals,
        intervals_within=lambda intervals, first, last: _within(
            intervals, datetime.fromisoformat(first), datetime.fromisoformat(last)
        ),
    )
    coordinator: Any = SimpleNamespace(
        home_config=SimpleNamespace(averages_hours=True, time_zone=BERLIN),
        interval_pool=pool,
        _complete_prices=lambda intervals, _around: intervals,
    )

    intervals, _ = await ElectricityPricesDataUpdateCoordinator.async_get_intervals(
        coordinator, start, datetime(2026, 10, 25, 2, fold=1, tzinfo=BERLIN)
    )

    assert len(intervals) == quarters
