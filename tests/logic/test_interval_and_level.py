"""The interval model, the quarter-hour form and the calculated price level."""

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.logic.interval import (
    QUARTER_HOUR,
    ElectricityPricesInterval,
    to_price_data,
    to_quarter_hours,
)
from custom_components.electricity_prices.logic.price.level import calculate_levels, classify_level

BERLIN = ZoneInfo("Europe/Berlin")
REFERENCE = json.loads((Path(__file__).parent / "fixtures" / "tibber_levels_de.json").read_text(encoding="utf-8"))
START = datetime(2026, 11, 2, tzinfo=UTC)


def _interval(start: datetime, minutes: int = 15, total: float = 0.3, **kwargs: str) -> ElectricityPricesInterval:
    return ElectricityPricesInterval(
        start=start, end=start + timedelta(minutes=minutes), total=total, currency="EUR", **kwargs
    )


@pytest.mark.unit
@pytest.mark.parametrize("day", REFERENCE["days"])
def test_levels_from_spot_prices_match_tibber(day: str) -> None:
    """Spot price plus VAT and the fixed part gives Tibber's total and Tibber's level for every quarter hour."""
    reference = REFERENCE["days"][day]
    first = datetime.fromisoformat(day).replace(tzinfo=BERLIN).astimezone(UTC) - timedelta(days=3)
    intervals = [
        _interval(first + i * QUARTER_HOUR, total=(spot / 10 * 1.19 + 18.64) / 100)
        for i, spot in enumerate(reference["spot_from_three_days_before"])
    ]

    result = to_price_data(intervals, BERLIN)[-96:]

    assert [item["level"] for item in result] == [level for _, level in reference["tibber"]]
    assert [item["total"] * 100 for item in result] == pytest.approx(
        [price for price, _ in reference["tibber"]], abs=0.01
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("price", "average", "level"),
    [
        (60, 100, "VERY_CHEAP"),
        (61, 100, "CHEAP"),
        (90, 100, "CHEAP"),
        (91, 100, "NORMAL"),
        (114, 100, "NORMAL"),
        (116, 100, "EXPENSIVE"),
        (139, 100, "EXPENSIVE"),
        (141, 100, "VERY_EXPENSIVE"),
        (-200, -100, "VERY_CHEAP"),
        (50, -100, "VERY_EXPENSIVE"),
        (5, 0, None),
    ],
)
def test_classify_level(price: float, average: float, level: str | None) -> None:
    """The thresholds hold, and a negative average keeps cheap and expensive the right way round."""
    assert classify_level(price, average) == level


@pytest.mark.unit
def test_no_level_without_enough_history() -> None:
    """The first days of a series and the time after a long gap have no level instead of a wrong one."""
    series = [(START + i * QUARTER_HOUR, 0.3) for i in range(400)]
    levels = calculate_levels(series)
    assert levels[259] is None
    assert levels[260] == "NORMAL"

    after_gap = [(start + timedelta(days=2), price) for start, price in series[300:]]
    assert calculate_levels(series[:300] + after_gap)[300] is None


@pytest.mark.unit
def test_provider_level_wins() -> None:
    """A level stated by the source is kept; without one or enough history the level is None."""
    data = to_price_data([_interval(START, provider_level="CHEAP"), _interval(START + QUARTER_HOUR)], BERLIN)
    assert [item["level"] for item in data] == ["CHEAP", None]


@pytest.mark.unit
@pytest.mark.parametrize(("day", "count"), [((2026, 10, 25), 100), ((2026, 3, 29), 92), ((2026, 11, 2), 96)])
def test_hourly_prices_become_quarter_hours_across_clock_changes(day: tuple[int, int, int], count: int) -> None:
    """A local day has 92, 96 or 100 distinct quarter hours, each with its hour's price."""
    start = datetime(*day, tzinfo=BERLIN).astimezone(UTC)
    intervals = [_interval(start + timedelta(hours=i), 60, total=i) for i in range(count // 4)]

    data = to_price_data(list(reversed(intervals)), BERLIN)

    assert len({item["startsAt"].astimezone(UTC) for item in data}) == count
    assert [item["total"] for item in data] == [i // 4 for i in range(count)]
    assert {item["startsAt"].date() for item in data} == {datetime(*day, tzinfo=BERLIN).date()}


@pytest.mark.unit
def test_invalid_intervals_are_rejected() -> None:
    """Naive times, reversed, overlapping and odd-length intervals raise instead of shifting prices."""
    with pytest.raises(ValueError, match="timezone"):
        _interval(datetime(2026, 11, 2))
    with pytest.raises(ValueError, match="before its start"):
        _interval(START, 0)
    with pytest.raises(ValueError, match="overlaps"):
        to_quarter_hours([_interval(START, 60), _interval(START + timedelta(minutes=30))])
    with pytest.raises(ValueError, match="multiple of 15"):
        to_quarter_hours([_interval(START, 20)])
