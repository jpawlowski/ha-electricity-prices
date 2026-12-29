"""The plan_battery action in a real Home Assistant."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

REQUEST: dict[str, Any] = {
    "battery_capacity_kwh": 2,
    "current_soc_percent": 10,
    "average_consumption_w": 200,
    "max_charge_power_w": 800,
    "allow_grid_charging": True,
}


async def _plan(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    result = await hass.services.async_call(DOMAIN, "plan_battery", data, blocking=True, return_response=True)
    assert result is not None
    return dict(result)


@pytest.mark.integration
async def test_bands_and_block_cover_the_known_prices(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """One band per quarter hour from the running one on, today and tomorrow."""
    plan = await _plan(hass, REQUEST)

    start, end = dt_util.parse_datetime(plan["plan_start"]), dt_util.parse_datetime(plan["plan_end"])
    assert start and end
    assert plan["success"] is True
    assert plan["includes_tomorrow"] is True
    assert plan["price_unit"] == "ct/kWh"
    assert dt_util.utcnow() - start < timedelta(minutes=15)
    assert len(plan["bands"]) == (end - start) // timedelta(minutes=15)
    assert (plan["charging"] is None) == (plan["reason"] is not None)


@pytest.mark.integration
async def test_without_charging_there_are_only_bands(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """The state of charge is not needed then."""
    plan = await _plan(hass, {"battery_capacity_kwh": 2, "average_consumption_w": 200})

    assert plan["bands"]
    assert plan["charging"] is None
    assert plan["reason"] == "charging_not_allowed"


@pytest.mark.integration
@pytest.mark.parametrize(
    ("changes", "key"),
    [
        pytest.param(
            {"reserve_soc_percent": 30, "target_soc_percent": 25}, "battery_target_below_reserve", id="below-reserve"
        ),
        pytest.param({"current_soc_percent": None}, "battery_charging_needs", id="no-state-of-charge"),
        pytest.param({"max_charge_power_w": None}, "battery_charging_needs", id="no-power"),
    ],
)
async def test_settings_that_cannot_work_are_named(
    hass: HomeAssistant, init_integration: MockConfigEntry, changes: dict[str, Any], key: str
) -> None:
    """Each mistake has its own message."""
    data = {name: value for name, value in {**REQUEST, **changes}.items() if value is not None}

    with pytest.raises(ServiceValidationError) as raised:
        await _plan(hass, data)

    assert raised.value.translation_key == key


@pytest.mark.integration
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("average_consumption_w", "0"),
        ("max_charge_power_w", "0"),
        ("round_trip_efficiency", "0"),
        ("battery_capacity_kwh", "0"),
        ("current_soc_percent", "101"),
    ],
)
async def test_a_value_from_an_entity_has_the_same_limits(
    hass: HomeAssistant, init_integration: MockConfigEntry, field: str, value: str
) -> None:
    """The schema only saw the name of the entity."""
    hass.states.async_set("sensor.value", value)

    with pytest.raises(ServiceValidationError) as raised:
        await _plan(hass, {**REQUEST, field: "sensor.value"})

    assert raised.value.translation_key == "battery_value_out_of_range"


def _autumn_intervals(first_day: datetime, days: int) -> list[dict[str, Any]]:
    """Quarter hours stepped in real time, so that the night the clocks go back has its repeated hour."""
    start = first_day.astimezone(UTC)
    end = (first_day + timedelta(days=days)).astimezone(UTC)
    return [
        {
            "startsAt": (start + index * timedelta(minutes=15)).astimezone(first_day.tzinfo).isoformat(),
            "total": 0.25,
            "energy": 0.25,
            "tax": 0.0,
            "level": "NORMAL",
        }
        for index in range((end - start) // timedelta(minutes=15))
    ]


@pytest.mark.integration
async def test_the_night_the_clocks_go_back_is_planned_whole(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: AsyncMock, freezer: FrozenDateTimeFactory
) -> None:
    """100 quarter hours that day and 96 the next, although the pool hands out the repeated hour interleaved."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2026-10-25T00:00:10+02:00")
    with patch("tests.conftest._intervals", _autumn_intervals):
        config_entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()

        await _plan(hass, REQUEST)
        # The second time the prices come from the pool, which keeps them by the clock on the wall.
        plan = await _plan(hass, REQUEST)

        await hass.config_entries.async_unload(config_entry.entry_id)
    assert len(plan["bands"]) == 100 + 96
