"""The minutes in the attributes of the timing sensors, whose states show hours."""

from datetime import datetime
from typing import Any
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.coordinator.time_service import ElectricityPricesTimeService
from custom_components.electricity_prices.sensor.attributes.timing import add_period_timing_attributes
from custom_components.electricity_prices.sensor.calculators.timing import ElectricityPricesTimingCalculator
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .test_energy_charts_setup import entry
from .test_feed_in import _save

__all__ = ["entry"]

NOW = datetime(2027, 1, 13, 12, tzinfo=ZoneInfo("Europe/Berlin"))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("key", "attribute"),
    [
        ("best_price_remaining_minutes", "remaining_minutes"),
        ("peak_price_remaining_minutes", "remaining_minutes"),
        ("best_feed_in_remaining_minutes", "remaining_minutes"),
        ("current_price_phase_remaining_minutes", "remaining_minutes"),
        ("best_price_next_in_minutes", "next_in_minutes"),
        ("next_rising_phase_in_minutes", "next_in_minutes"),
        ("peak_price_period_duration", "period_duration_minutes"),
        ("current_price_phase_duration", "phase_duration_minutes"),
    ],
)
def test_the_attribute_is_the_value_in_minutes(key: str, attribute: str) -> None:
    """The calculators return minutes, so nothing is left to convert."""
    attributes: dict[str, Any] = {}

    add_period_timing_attributes(attributes, key, 30, time=ElectricityPricesTimeService(NOW))

    assert attributes[attribute] == 30


@pytest.mark.unit
@pytest.mark.parametrize("key", ["best_price_period_duration", "current_price_phase_duration"])
def test_a_duration_is_no_countdown(key: str) -> None:
    """It holds for the whole period, so its time does not change every 30 seconds."""
    attributes: dict[str, Any] = {}

    add_period_timing_attributes(
        attributes, key, 90, time=ElectricityPricesTimeService(NOW.replace(minute=20, second=45))
    )

    assert attributes["timestamp"] == NOW.replace(minute=15)


@pytest.mark.unit
@pytest.mark.parametrize("periods", [None, {"periods": []}])
def test_without_a_period_there_is_no_time_until_one(periods: dict[str, Any] | None) -> None:
    """0 would read as a period that starts now."""
    coordinator = Mock(data={"priceInfo": [{}], "pricePeriods": {"best_price": periods}})
    calculator = ElectricityPricesTimingCalculator(coordinator)

    values = {
        value_type: calculator.get_period_timing_value(period_type="best_price", value_type=value_type)
        for value_type in ("next_in_minutes", "remaining_minutes", "progress")
    }

    assert values == {"next_in_minutes": None, "remaining_minutes": 0, "progress": 0}


@pytest.mark.integration
@pytest.mark.freeze_time("2026-12-29T09:05:00+00:00")
async def test_a_running_period_shows_the_same_time_left_twice(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The state is in hours and the attribute in minutes."""
    await _save(hass, entry, enabled=True, components=[])
    [entity_id] = [
        item.entity_id
        for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if item.translation_key == "best_feed_in_remaining_minutes"
    ]

    state = hass.states.get(entity_id)

    assert state is not None
    assert state.attributes["unit_of_measurement"] == "h"
    assert state.attributes["remaining_minutes"] > 0
    assert state.attributes["remaining_minutes"] == round(float(state.state) * 60)
