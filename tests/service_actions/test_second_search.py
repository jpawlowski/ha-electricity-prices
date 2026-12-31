"""A choice by smoothed prices that misses `min_distance_from_avg` gives way to one by real prices."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from custom_components.electricity_prices.service_actions import plan_charging as charging_module
from custom_components.electricity_prices.service_actions.find_cheapest_block import _attempt_find_block
from custom_components.electricity_prices.service_actions.find_cheapest_hours import _attempt_find_hours
from homeassistant.core import ServiceCall
from tests.service_actions.test_plan_charging import _build_fake_entry_and_coordinator, _make_intervals

pytestmark = pytest.mark.unit

FLAT = [0.30] * 6
# Cheap with one quarter hour at 40 ct in its middle, which smoothing prices at 10 ct
CHEAP_WITH_A_SPIKE = [0.10, 0.10, 0.10, 0.40, 0.10, 0.10, 0.10]
# A little dearer, and free of spikes
CHEAP = [0.12] * 4
PRICES = [0.60, *FLAT, *CHEAP_WITH_A_SPIKE, *FLAT, *CHEAP, *FLAT]
SPIKE = 10
CHEAP_STARTS_AT = 20
# The average is 25 ct: the block with the spike is 30 % below it, the other one 52 %
DISTANCE = 40


def _options(**kwargs: Any) -> dict[str, Any]:
    return {"max_price_level": None, "min_price_level": None, "smooth_outliers": True, "reverse": False} | kwargs


def _starts(result: dict) -> list[str]:
    return [interval["startsAt"] for interval in result["intervals"]]


@pytest.mark.parametrize(
    ("attempt", "kwargs"),
    [
        pytest.param(_attempt_find_block, {"duration_intervals": 4, "power_profile": None}, id="block"),
        pytest.param(_attempt_find_hours, {"total_intervals": 4, "min_segment_intervals": 4}, id="hours"),
    ],
)
def test_the_real_prices_are_searched_when_the_smoothed_choice_is_too_close(
    attempt: Any, kwargs: dict[str, Any]
) -> None:
    intervals = _make_intervals(PRICES)

    without, _ = attempt(intervals, **_options(min_distance_from_avg=None, **kwargs))
    result, reason = attempt(intervals, **_options(min_distance_from_avg=DISTANCE, **kwargs))

    assert intervals[SPIKE]["startsAt"] in _starts(without), "without a distance the smoothed price decides"
    assert reason == ""
    assert _starts(result) == [each["startsAt"] for each in intervals[CHEAP_STARTS_AT : CHEAP_STARTS_AT + 4]]


async def test_the_charging_plan_searches_the_real_prices_too(monkeypatch: pytest.MonkeyPatch) -> None:
    intervals = _make_intervals(PRICES)
    target = _build_fake_entry_and_coordinator(intervals)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(charging_module, "resolve_service_target", lambda _hass, _device_id="": target)
    monkeypatch.setattr(charging_module, "resolve_home_timezone", lambda _coord: "UTC")
    monkeypatch.setattr(
        charging_module, "resolve_search_range", lambda *_args: (start, start + timedelta(minutes=15 * len(PRICES)))
    )
    monkeypatch.setattr(charging_module, "get_display_unit_factor", lambda _entry: 1)
    monkeypatch.setattr(charging_module, "get_display_unit_string", lambda _entry, _currency: "EUR/kWh")
    data = {
        "battery_capacity_kwh": 10.0,
        "current_soc_percent": 20.0,
        "target_soc_percent": 90.0,
        "max_charge_power_w": 4000,
        # Without losses, 7 kWh to store are 7 quarter hours
        "charging_efficiency": 1.0,
        # Seven quarter hours: the run with the spike averages 14.3 ct, six of its others and one more 10.3 ct
        "min_distance_from_avg": 45.0,
        "use_base_unit": True,
        "smooth_outliers": True,
        "allow_relaxation": False,
    }

    response = cast(
        "dict[str, Any]",
        await charging_module.handle_plan_charging(cast("ServiceCall", SimpleNamespace(hass=object(), data=data))),
    )

    assert response["intervals_found"] is True
    chosen = [each["price"] for each in response["charging"]["schedule"]["intervals"]]
    assert sorted(chosen) == [0.10] * 6 + [0.12]
