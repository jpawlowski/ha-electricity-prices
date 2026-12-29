"""The "next start" of the period timing sensors."""

from datetime import datetime, timedelta
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.coordinator.time_service import ElectricityPricesTimeService
from custom_components.electricity_prices.sensor.calculators.timing import ElectricityPricesTimingCalculator

BERLIN = ZoneInfo("Europe/Berlin")


def _at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 13, hour, minute, tzinfo=BERLIN)


PERIODS = [{"start": _at(a), "end": _at(a) + timedelta(hours=1)} for a in (7, 17, 21)]


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["best_price", "peak_price", "best_feed_in"])
@pytest.mark.parametrize(
    ("now", "expected"),
    [
        pytest.param(_at(6), _at(7), id="before-the-first"),
        pytest.param(_at(7), _at(17), id="as-it-starts"),
        pytest.param(_at(7, 30), _at(17), id="while-it-runs"),
        pytest.param(_at(17, 30), _at(21), id="while-the-second-runs"),
        pytest.param(_at(21, 30), None, id="while-the-last-runs"),
    ],
)
def test_the_next_start_is_the_first_one_after_now(kind: str, now: datetime, expected: datetime | None) -> None:
    """A running period is not the next one, and none is skipped for it."""
    data = (
        {"feedInPeriods": {"periods": PERIODS}}
        if kind == "best_feed_in"
        else {"pricePeriods": {kind: {"periods": PERIODS}}}
    )
    coordinator = Mock(data=data, time=ElectricityPricesTimeService(now))
    calculator = ElectricityPricesTimingCalculator(coordinator)

    assert calculator.get_period_timing_value(period_type=kind, value_type="next_start_time") == expected
