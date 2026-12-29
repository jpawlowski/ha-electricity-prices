"""`min_distance_from_avg` with a power profile: a block is judged by the mean it is chosen by."""

from datetime import datetime, timedelta
import random
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.service_actions.find_cheapest_block import _attempt_find_block
from custom_components.electricity_prices.service_actions.find_cheapest_hours import _attempt_find_hours
from custom_components.electricity_prices.service_actions.helpers import check_min_distance_from_avg

pytestmark = pytest.mark.unit

START = datetime(2026, 12, 7, tzinfo=ZoneInfo("Europe/Berlin"))
# Two quarter hours of heating, then almost nothing
HEATING_FIRST = [2000, 2000, 100, 100]
# The second hour is cheap for its first half only: 0.119 by consumption, 0.30 as a plain mean
CHEAP_WHILE_HEATING = [0.30] * 4 + [0.10, 0.10, 0.50, 0.50] + [0.30] * 4
# The last hour is cheap for its second half only: 0.19 as a plain mean, 0.271 by consumption
CHEAP_AFTER_HEATING = [0.30] * 8 + [0.28, 0.28, 0.10, 0.10]


def _intervals(prices: list[float]) -> list[dict[str, Any]]:
    return [
        {"startsAt": (START + timedelta(minutes=15 * index)).isoformat(), "total": price, "level": "NORMAL"}
        for index, price in enumerate(prices)
    ]


def _block(prices: list[float], **kwargs: Any) -> tuple[dict | None, str]:
    options = {"max_price_level": None, "min_price_level": None, "smooth_outliers": False} | kwargs
    return _attempt_find_block(_intervals(prices), **options)


@pytest.mark.parametrize(("sign", "reverse"), [(1, False), (-1, True)], ids=["cheapest", "most-expensive"])
def test_a_block_that_keeps_the_distance_by_consumption_is_found(sign: int, *, reverse: bool) -> None:
    prices = [0.30 + sign * (price - 0.30) for price in CHEAP_WHILE_HEATING]

    result, reason = _block(
        prices, duration_intervals=4, min_distance_from_avg=20, power_profile=HEATING_FIRST, reverse=reverse
    )

    assert reason == ""
    assert result is not None
    assert result["intervals"][0]["startsAt"] == (START + timedelta(hours=1)).isoformat()


@pytest.mark.parametrize(
    ("sign", "reverse", "reason"),
    [
        (1, False, "window_above_distance_threshold"),
        (-1, True, "window_below_distance_threshold"),
    ],
    ids=["cheapest", "most-expensive"],
)
def test_a_block_that_only_the_plain_mean_lets_pass_is_not(sign: int, *, reverse: bool, reason: str) -> None:
    """It is cheap only when the appliance needs next to nothing, which saves next to nothing."""
    prices = [0.30 + sign * (price - 0.30) for price in CHEAP_AFTER_HEATING]
    options = {"duration_intervals": 4, "min_distance_from_avg": 10, "reverse": reverse}

    assert _block(prices, power_profile=HEATING_FIRST, **options) == (None, reason)
    assert _block(prices, power_profile=None, **options)[0] is not None


@pytest.mark.parametrize(("distance", "found"), [(30, True), (35, False)])
def test_hours_are_judged_by_the_plain_mean(distance: int, *, found: bool) -> None:
    """They are chosen by their plain price, a third below the average here, whatever a profile says."""
    result, _ = _attempt_find_hours(
        _intervals(CHEAP_WHILE_HEATING),
        max_price_level=None,
        min_price_level=None,
        total_intervals=4,
        min_segment_intervals=1,
        smooth_outliers=False,
        min_distance_from_avg=distance,
        reverse=False,
    )

    assert (result is not None) is found


@pytest.mark.parametrize("with_profile", [False, True])
def test_a_block_is_found_exactly_when_one_keeps_the_distance(*, with_profile: bool) -> None:
    """Compare with every window of small random ranges, in both directions."""
    rng = random.Random(20261229)
    found = 0
    for _ in range(500):
        prices = [rng.choice([-0.05, 0.1, 0.2, 0.21, 0.22, 0.35, 0.4]) for _ in range(rng.randint(8, 11))]
        count, distance, reverse = rng.randint(2, 4), round(rng.uniform(1, 45), 1), rng.random() < 0.5
        profile = [rng.choice([100, 800, 2000]) for _ in range(count)]
        weights = profile if with_profile else [1] * count
        means = [
            sum(price * weight for price, weight in zip(prices[first : first + count], weights, strict=True))
            / sum(weights)
            for first in range(len(prices) - count + 1)
        ]
        average = sum(prices) / len(prices)

        result, _reason = _block(
            prices,
            duration_intervals=count,
            min_distance_from_avg=distance,
            power_profile=profile if with_profile else None,
            reverse=reverse,
        )

        keeps = [check_min_distance_from_avg(mean, average, distance, reverse=reverse) for mean in means]
        assert (result is not None) == any(keeps), (prices, profile, distance, reverse)
        found += result is not None
    assert 100 < found < 500, "both outcomes occur"
