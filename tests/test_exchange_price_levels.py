"""Levels worked out from exchange prices agree with the ones Tibber states for the same days."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.common import load_json_object_fixture

from custom_components.electricity_prices.coordinator.exchange_prices import complete_exchange_prices
from custom_components.electricity_prices.logic.price.formula import ElectricityPricesFormula
from custom_components.electricity_prices.logic.price.level import calculate_levels, classify_level

BERLIN = ZoneInfo("Europe/Berlin")
QUARTER_HOUR = timedelta(minutes=15)
START = datetime(2026, 11, 2, tzinfo=UTC)


@pytest.mark.unit
@pytest.mark.parametrize("day", ["2026-11-07", "2026-11-27"])
def test_levels_from_exchange_prices_match_tibber(day: str) -> None:
    """Exchange price, VAT and the fixed part of a contract give Tibber's total and level in every quarter hour."""
    reference = load_json_object_fixture("tibber_levels_de.json")["days"][day]  # type: ignore[index, call-overload]
    first = datetime.fromisoformat(day).replace(tzinfo=BERLIN).astimezone(UTC) - timedelta(days=3)
    intervals = [
        {"startsAt": (first + i * QUARTER_HOUR).astimezone(BERLIN).isoformat(), "energy": spot / 1000}
        for i, spot in enumerate(reference["spot_from_three_days_before"])  # type: ignore[index, call-overload, arg-type]
    ]
    formula = ElectricityPricesFormula(surcharge=0.1864 / 1.19, vat_percent=19)

    result = complete_exchange_prices(intervals[-96:], intervals[:-96], formula, BERLIN)

    tibber: list[tuple[float, str]] = reference["tibber"]  # type: ignore[index, call-overload, assignment]
    assert [item["level"] for item in result] == [level for _, level in tibber]
    assert [item["total"] * 100 for item in result] == pytest.approx([price for price, _ in tibber], abs=0.01)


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
def test_completing_twice_changes_nothing() -> None:
    """A changed setting works out the prices again from intervals that are complete already."""
    intervals = [{"startsAt": START, "energy": 0.1, "level": "EXPENSIVE"}]
    formula = ElectricityPricesFormula(surcharge=0.1, vat_percent=20)

    once = complete_exchange_prices(intervals, [], formula, BERLIN)

    assert once == [{"startsAt": START, "energy": 0.1, "total": 0.24, "tax": 0.14}]
    assert complete_exchange_prices(once, [], formula, BERLIN) == once
