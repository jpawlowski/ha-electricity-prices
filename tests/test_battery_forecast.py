"""How often a battery is planned while its solar forecast gives no answer, with a real Energy dashboard."""

from datetime import timedelta
from typing import Any
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.electricity_prices.coordinator import battery as module
from homeassistant.components.recorder import Recorder
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from tests.energy_dashboard import GRID, choose_sources, solar

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-07T10:00:05+00:00")]


@pytest.fixture
async def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """Prepare the recorder before Home Assistant starts, which the test library asks for."""


async def test_a_forecast_that_is_gone_is_asked_for_less_and_less(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    init_integration: MockConfigEntry,
) -> None:
    """Its integration was removed, but the dashboard still names it."""
    assert await async_setup_component(hass, "energy", {})
    await hass.async_block_till_done()
    await choose_sources(hass, GRID, solar("gone"))
    hass.states.async_set("sensor.soc", "50", {"unit_of_measurement": "%"})
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((init_integration.entry_id, "battery"), context={"source": SOURCE_USER})

    plans: list[int] = []
    with patch.object(module, "plan_battery", wraps=module.plan_battery) as plan:
        await subentries.async_configure(
            result["flow_id"],
            {"soc_entity": "sensor.soc", "capacity_kwh": 2, "charge_power_w": 800, "discharge_power_w": 800},
        )
        await hass.async_block_till_done(wait_background_tasks=True)
        for _ in range(2):
            plan.reset_mock()
            for _ in range(60):
                freezer.tick(timedelta(minutes=1))
                async_fire_time_changed(hass)
                await hass.async_block_till_done()
            plans.append(plan.call_count)
    await async_wait_recording_done(hass)

    # Soon at first, as it may only not be ready yet, and then every half hour besides the quarter hours
    assert 5 <= plans[0] <= 10
    assert plans[1] <= 6
