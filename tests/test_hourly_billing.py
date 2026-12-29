"""Prices of contracts that bill the mean of each clock hour."""

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.coordinator.price_completion import average_hours, complete_prices
from custom_components.electricity_prices.logic.price.components import (
    ElectricityPricesComponent,
    ElectricityPricesFeedInModel,
    ElectricityPricesPriceModel,
)

BERLIN = ZoneInfo("Europe/Berlin")
NOON = datetime(2026, 12, 29, 12, tzinfo=BERLIN)
ENERGY = [0.04, 0.08, 0.12, 0.16]

pytestmark = pytest.mark.unit


def _intervals() -> list[dict[str, Any]]:
    return [
        {
            "startsAt": (NOON + timedelta(minutes=15 * index)).isoformat(),
            "total": 1.2 * price,
            "energy": price,
            "tax": 0.2 * price,
            "level": "CHEAP",
        }
        for index, price in enumerate(ENERGY)
    ]


def _complete(
    intervals: list[dict[str, Any]], history: list[dict[str, Any]] | None = None, **options: Any
) -> list[dict[str, Any]]:
    return complete_prices(
        intervals,
        history or [],
        ElectricityPricesPriceModel(),
        BERLIN,
        has_exchange_price=True,
        states_levels=True,
        **options,
    )


def test_every_part_of_the_price_is_the_mean() -> None:
    """The level of the source belongs to its quarter hour, so it does not stay."""
    completed = _complete(_intervals(), hourly=True)

    assert [(each["total"], each["energy"], each["tax"]) for each in completed] == [(0.12, 0.1, 0.02)] * 4
    assert all(each.get("level") != "CHEAP" for each in completed)


def test_the_setting_can_be_turned_off_again() -> None:
    """What the source said is kept."""
    again = _complete(_complete(_intervals(), hourly=True))

    assert [each["energy"] for each in again] == ENERGY
    assert [each["level"] for each in again] == ["CHEAP"] * 4


def test_a_part_of_an_hour_uses_the_whole_hour() -> None:
    """The rest comes with the history."""
    [completed] = _complete(_intervals()[1:2], _intervals(), hourly=True)

    assert completed["energy"] == 0.1


@pytest.mark.parametrize(
    ("hourly", "feed_in_hourly", "energy", "feed_in"), [(True, False, 0.1, 0.16), (False, True, 0.16, 0.1)]
)
def test_feeding_in_can_be_billed_differently(
    *, hourly: bool, feed_in_hourly: bool, energy: float, feed_in: float
) -> None:
    """Both start from what the source said."""
    model = ElectricityPricesFeedInModel(hourly=feed_in_hourly)
    completed = _complete(_complete(_intervals(), feed_in=model, hourly=hourly), feed_in=model, hourly=hourly)[-1]

    assert (completed["energy"], completed["feed_in"]) == (energy, feed_in)


def test_an_hour_that_lacks_a_quarter_has_no_price() -> None:
    """The mean of the rest would look right and be wrong. The quarter hours themselves are fine."""
    gap = _intervals()[:3]

    assert _complete(gap, hourly=True) == []
    [first, *_] = _complete(gap, feed_in=ElectricityPricesFeedInModel(hourly=True))
    assert first["energy"] == 0.04
    assert "feed_in" not in first


def test_prices_from_when_the_auction_had_hours() -> None:
    """One interval is the whole hour there."""
    start = datetime(2025, 9, 20, 10, tzinfo=BERLIN)
    old = [
        {"startsAt": (start + timedelta(hours=hour)).isoformat(), "total": 0.1 + hour, "energy": None, "tax": None}
        for hour in range(2)
    ]

    assert [each["total"] for each in _complete(old, hourly=True)] == [0.1, 1.1]


def test_an_energy_price_that_lacks_a_quarter_is_left_out() -> None:
    """The one of the quarter hour does not go with the mean of the rest."""
    intervals = _intervals()
    intervals[3]["energy"] = None

    assert all("energy" not in each and each["total"] == 0.12 for each in _complete(intervals, hourly=True))


def test_the_hour_that_is_there_twice() -> None:
    """When the clock goes back, two hours have the same local time."""
    first = datetime(2026, 10, 25, 0, tzinfo=UTC)
    prices = {
        first + timedelta(minutes=15 * index): dict.fromkeys(("total", "energy"), index // 4) for index in range(8)
    }

    assert [mean["energy"] for mean in average_hours(prices).values()] == [0.0, 1.0]


def test_components_change_within_the_hour() -> None:
    """They come on top of the mean."""
    fee = ElectricityPricesComponent.from_dict(
        {"kind": "grid_fee", "value": 0.05, "vat": False, "windows": ["12:30-13:00"]}
    )
    completed = complete_prices(
        _intervals(),
        [],
        ElectricityPricesPriceModel(components=(fee,)),
        BERLIN,
        has_exchange_price=True,
        states_levels=True,
        hourly=True,
    )

    assert [each["total"] for each in completed] == pytest.approx([0.12, 0.12, 0.17, 0.17])
