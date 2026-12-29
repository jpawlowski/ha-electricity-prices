"""Levels worked out from exchange prices agree with the ones Tibber states for the same days."""

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.common import load_json_object_fixture

from custom_components.electricity_prices.coordinator.price_completion import complete_prices
from custom_components.electricity_prices.logic.price.components import (
    ElectricityPricesComponent,
    ElectricityPricesComponentKind as Kind,
    ElectricityPricesPriceModel,
)
from custom_components.electricity_prices.logic.price.level import calculate_levels, classify_level

BERLIN = ZoneInfo("Europe/Berlin")
QUARTER_HOUR = timedelta(minutes=15)
START = datetime(2026, 11, 2, tzinfo=UTC)


def _model(margin: float, vat: float) -> ElectricityPricesPriceModel:
    """Return a margin with VAT on top of a net price."""
    return ElectricityPricesPriceModel(
        components=(
            ElectricityPricesComponent(kind=Kind.MARGIN, value=margin),
            ElectricityPricesComponent(kind=Kind.VAT, value=vat),
        )
    )


@pytest.mark.unit
@pytest.mark.parametrize("day", ["2026-11-07", "2026-11-27"])
def test_levels_from_exchange_prices_match_tibber(day: str) -> None:
    """Exchange price, VAT and the fixed part of a contract give Tibber's total and level in every quarter hour."""
    reference = load_json_object_fixture("tibber_levels_de.json")["days"][day]  # type: ignore[index, call-overload]
    first = datetime.fromisoformat(day).replace(tzinfo=BERLIN).astimezone(UTC) - timedelta(days=3)
    intervals = [
        {
            "startsAt": (first + i * QUARTER_HOUR).astimezone(BERLIN).isoformat(),
            "energy": spot / 1000,
            "total": spot / 1000,
        }
        for i, spot in enumerate(reference["spot_from_three_days_before"])  # type: ignore[index, call-overload, arg-type]
    ]
    model = _model(0.1864 / 1.19, 19)

    result = complete_prices(
        intervals[-96:], intervals[:-96], model, BERLIN, has_exchange_price=True, states_levels=False
    )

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
        (115, 100, "EXPENSIVE"),
        (139, 100, "EXPENSIVE"),
        (140, 100, "VERY_EXPENSIVE"),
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
def test_completing_again_starts_from_the_source() -> None:
    """A changed setting works out the prices from complete intervals; without components, the source is back."""
    intervals = [{"startsAt": START, "total": 0.13, "energy": 0.1, "tax": 0.03, "level": "EXPENSIVE"}]

    def complete(intervals: list[dict[str, Any]], margin: float) -> list[dict[str, Any]]:
        return complete_prices(intervals, [], _model(margin, 20), BERLIN, has_exchange_price=True, states_levels=True)

    once = complete(intervals, 0.1)

    source = {"total": 0.13, "energy": 0.1, "tax": 0.03, "level": "EXPENSIVE"}
    assert once == [{"startsAt": START, "energy": 0.1, "total": 0.276, "tax": 0.176, "source": source}]
    assert complete(once, 0.1) == once
    assert (
        complete_prices(once, [], ElectricityPricesPriceModel(), BERLIN, has_exchange_price=True, states_levels=True)
        == intervals
    )
