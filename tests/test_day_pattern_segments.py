"""Segment boundaries of the day pattern."""

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.electricity_prices.logic.period_handlers.day_pattern import (
    _detect_segments,
    _find_significant_extrema,
)

DAY = datetime(2026, 10, 16, tzinfo=UTC)
TIMES = [DAY + timedelta(minutes=15 * i) for i in range(96)]
# Rising to 18:15, falling after it
PRICES = [float(i) if i <= 73 else float(146 - i) for i in range(96)]


@pytest.mark.unit
def test_last_segment_lasts_until_midnight() -> None:
    """Nothing takes over after 23:45, so the last segment ends at midnight, not at 23:45."""
    segments = _detect_segments([{"idx": 73}], PRICES, TIMES)

    assert [(s["type"], s["start"], s["end"]) for s in segments] == [
        ("rising", TIMES[0].isoformat(), TIMES[73].isoformat()),
        ("falling", TIMES[73].isoformat(), (DAY + timedelta(days=1)).isoformat()),
    ]


@pytest.mark.unit
@pytest.mark.parametrize("price", [-0.05, 0.0, 0.08])
def test_constant_price_is_one_flat_segment(price: float) -> None:
    """A price that never changes neither rises nor falls, and has no minimum or maximum."""
    prices = [price] * 96
    extrema = _find_significant_extrema(prices, min_amplitude=0.0)

    assert extrema == []
    assert [s["type"] for s in _detect_segments(extrema, prices, TIMES)] == ["flat"]
    assert [s["type"] for s in _detect_segments([{"idx": 40}], prices, TIMES)] == ["flat", "flat"]
