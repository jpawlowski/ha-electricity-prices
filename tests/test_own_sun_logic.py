"""What a run costs with one's own sun, quarter hour by quarter hour."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from custom_components.electricity_prices.logic.own_sun import RunCost, RunWithSun
from custom_components.electricity_prices.logic.price_window import find_cheapest_contiguous_window

pytestmark = pytest.mark.unit

NOON = datetime(2026, 6, 1, 10, tzinfo=UTC)


def _interval(price: float, feed_in: float | None = None, start: datetime = NOON) -> dict[str, Any]:
    paid = {} if feed_in is None else {"feed_in": feed_in}
    return {"startsAt": start.isoformat(), "total": price} | paid


@pytest.mark.parametrize(
    ("price", "feed_in", "surplus", "expected"),
    [
        pytest.param(0.30, 0.08, 0.0, RunCost(0.0, 0.5, 0.15, 0.0), id="no-sun"),
        pytest.param(0.30, 0.08, 0.2, RunCost(0.2, 0.3, 0.09, 0.016), id="part-of-it"),
        pytest.param(0.30, 0.08, 2.0, RunCost(0.5, 0.0, 0.0, 0.04), id="all-of-it"),
        pytest.param(0.30, None, 2.0, RunCost(0.5, 0.0, 0.0, 0.0), id="nobody-pays"),
        pytest.param(0.30, -0.02, 2.0, RunCost(0.5, 0.0, 0.0, -0.01), id="feeding-in-costs-money"),
        pytest.param(-0.10, -0.12, 0.2, RunCost(0.2, 0.3, -0.03, -0.024), id="negative-prices"),
    ],
)
def test_the_cost_of_a_quarter_hour(price: float, feed_in: float | None, surplus: float, expected: RunCost) -> None:
    found = RunWithSun({NOON: surplus}, energy_kwh=0.5).cost([_interval(price, feed_in)])

    for name in ("from_sun_kwh", "from_grid_kwh", "grid_cost", "missed_feed_in"):
        assert getattr(found, name) == pytest.approx(getattr(expected, name)), name
    assert found.cost == pytest.approx(expected.grid_cost + expected.missed_feed_in)


def test_a_profile_puts_its_heating_into_the_sun() -> None:
    """The price is the same all the time, so only the place of the strong first quarter hour decides."""
    starts = [NOON + timedelta(minutes=15 * number) for number in range(6)]
    intervals = [_interval(0.30, 0.05, start) for start in starts]
    run = RunWithSun({starts[3]: 0.5}, power_profile=[2000, 100])
    loads = run.loads(2)

    found = find_cheapest_contiguous_window(
        intervals, 2, power_profile=[2000, 100], cost_at=lambda each, place: run.cost_of(each, loads[place]).cost
    )

    assert found is not None
    assert found["start"] == starts[3].isoformat()


def test_prices_without_sun_stay_exactly_as_they_are() -> None:
    intervals = [_interval(0.1 + 0.2)]

    assert RunWithSun({}, energy_kwh=0.7).priced(intervals, 3) == intervals
