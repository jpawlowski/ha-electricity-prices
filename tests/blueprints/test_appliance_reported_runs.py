"""The appliance blueprints report what a run took and plan the next one with it."""

from datetime import timedelta
from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
import pytest

from custom_components.electricity_prices.utils import appliance_runs
from homeassistant.core import HomeAssistant
from tests.blueprints.test_appliance_home_connect_local import (
    ENERGY,
    OPERATION,
    Appliance,
    _setup,
    stop_automation,  # noqa: F401 - An autouse fixture for this module too
)

KWH = {"unit_of_measurement": "kWh"}


def _recorded(hass: HomeAssistant) -> list[list[float]]:
    return [
        run
        for appliance in appliance_runs.appliances(hass).values()
        for runs in appliance["programs"].values()
        for run in runs
    ]


async def _run(appliance: Appliance, end: str, *, minutes: int = 120) -> None:
    await appliance.set(OPERATION, "run")
    await appliance.wait(6)
    await appliance.set(ENERGY, "10.6", KWH)
    await appliance.wait(minutes * 60 - 6)
    await appliance.set(OPERATION, end)


async def _metered(hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory) -> Appliance:
    hass.states.async_set(ENERGY, "10.0", KWH)
    appliance = await _setup(hass, tmp_path, freezer, energy_sensor=ENERGY)
    await appliance.close_door_and_enable_remote_start()
    await appliance.wait(60)
    return appliance


async def test_a_finished_run_is_reported_once_and_planned_with(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Also when the end is seen twice; the next load is planned with it."""
    appliance = await _metered(hass, tmp_path, freezer)

    await _run(appliance, "finished")
    await appliance.set(OPERATION, "run")
    await appliance.set(OPERATION, "finished")

    assert _recorded(hass) == [[0.6, pytest.approx(120, abs=1)]]


@pytest.mark.parametrize("end", ["aborting", "ready"])
async def test_a_run_that_did_not_finish_is_not_reported(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, end: str
) -> None:
    """The appliance says that it was broken off."""
    appliance = await _metered(hass, tmp_path, freezer)

    await _run(appliance, end)

    assert not _recorded(hass)


async def test_nothing_is_reported_without_an_energy_meter(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """There is nothing to say about what it used."""
    appliance = await _setup(hass, tmp_path, freezer)
    await appliance.close_door_and_enable_remote_start()
    await appliance.wait(60)

    await appliance.set(OPERATION, "run")
    await appliance.wait(3600)
    await appliance.set(OPERATION, "finished")

    assert not _recorded(hass)


@pytest.mark.parametrize(("runtime", "expected"), [("unknown", "01:00:00"), ("2.42", "02:30:00")])
async def test_the_learned_time_fills_in_where_the_appliance_reports_none(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, runtime: str, expected: str
) -> None:
    """What the appliance says comes first."""
    appliance = await _setup(hass, tmp_path, freezer)
    appliance_runs.appliances(hass)[f"device:{appliance.device_id}"] = {
        "type": "dishwasher",
        "programs": {"": [[0.8, 60]]},
    }
    hass.states.async_set("sensor.dishwasher_remaining", runtime, {"unit_of_measurement": "h"})

    await appliance.close_door_and_enable_remote_start()
    await appliance.wait(int(timedelta(minutes=1).total_seconds()))

    assert appliance.searches[0]["duration"] == expected
