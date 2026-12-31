"""The appliance blueprints report what a run took and plan the next one with it."""

from datetime import timedelta
from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
import pytest

from custom_components.electricity_prices.utils import appliance_runs
from homeassistant.core import HomeAssistant
from tests.blueprints.memory import remembered
from tests.blueprints.test_appliance_blueprints import PLUG, _setup_plug
from tests.blueprints.test_appliance_home_connect_local import (
    CONNECTION,
    ENERGY,
    OPERATION,
    REMOTE,
    Appliance,
    _setup,
    stop_automation,  # noqa: F401 - An autouse fixture for this module too
)
from tests.blueprints.test_waiting_for_a_day import _press
from tests.blueprints.test_waiting_for_prices import HOME_CONNECT, Prices, _appliance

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
    # No price sensor is chosen: the message about the end goes out all the same.
    assert any("Finished" in message.data["title"] for message in appliance.messages)
    assert remembered(hass)[5] > 0
    assert remembered(hass)[7] == 0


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


async def test_a_run_with_an_outage_is_not_learned(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Nine hours unreachable are no nine hours of washing."""
    appliance = await _metered(hass, tmp_path, freezer)
    await appliance.set(OPERATION, "run")
    await appliance.wait(1800)
    await appliance.set(ENERGY, "10.6", KWH)
    for entity in (OPERATION, CONNECTION, ENERGY):
        await appliance.set(entity, "unavailable")
    await appliance.wait(9 * 3600)
    await appliance.set(CONNECTION, "on")
    await appliance.set(ENERGY, "10.9", KWH)
    await appliance.set(OPERATION, "finished")
    await appliance.tick_through(600, step=60, fire_all=False)

    assert not _recorded(hass)


async def test_an_aborted_run_leaves_the_next_one_alone(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """A run started at the appliance counts from nothing."""
    appliance = await _metered(hass, tmp_path, freezer)
    await appliance.set(OPERATION, "run")
    await appliance.wait(1800)
    await appliance.set(ENERGY, "10.7", KWH)
    await appliance.set(OPERATION, "aborting")
    await appliance.set(OPERATION, "ready")
    await appliance.wait(600)
    # Hours later, after the appliance was off: what counts is when the program left, not the last change.
    await appliance.set(OPERATION, "inactive")
    await appliance.wait(6 * 3600)
    await appliance.set(OPERATION, "ready")
    await appliance.wait(60)
    await appliance.set(OPERATION, "run")
    await appliance.wait(3600)
    await appliance.set(ENERGY, "11.2", KWH)
    await appliance.set(OPERATION, "finished")

    assert _recorded(hass) == [[0.5, pytest.approx(60, abs=1)]]


async def test_energy_used_without_a_price_costs_the_average(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """A price that was unknown for a while does not make the run look cheap."""
    price = "sensor.current_price"
    hass.states.async_set(ENERGY, "10.0", KWH)
    hass.states.async_set(price, "25", {"unit_of_measurement": "ct/kWh"})
    appliance = await _setup(hass, tmp_path, freezer, energy_sensor=ENERGY, price_sensor=price)
    await appliance.close_door_and_enable_remote_start()
    await appliance.wait(60)
    await appliance.set(OPERATION, "run")
    await appliance.set(ENERGY, "10.4", KWH)
    await appliance.set(price, "unavailable")
    await appliance.set(ENERGY, "10.8", KWH)
    await appliance.set(price, "25", {"unit_of_measurement": "ct/kWh"})
    await appliance.set(OPERATION, "finished")

    assert "Used 0.80 kWh, cost 0.20 € (average 25.0 ct/kWh)" in appliance.messages[-1].data["message"]


async def test_the_dryer_after_no_delay_is_checked_against_the_deadline(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """The end of the wash counts, not the time the button was pressed."""
    appliance = await _setup(hass, tmp_path, freezer, appliance_type="washing_machine", followup_minutes=420)
    # Answers with the quarter hours of its window, which the search for a drying time reads.
    Prices(hass).until += timedelta(days=1)
    await appliance.set(REMOTE, "on")
    await appliance.press("NOW")

    assert "The dryer will not be done by 07:00." in appliance.messages[-1].data["message"]


@pytest.mark.parametrize("kind", HOME_CONNECT)
async def test_a_held_program_starts_after_the_dryer_button(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str
) -> None:
    """The new plan needs no waiting: the program goes out."""
    appliance, prices = await _appliance(
        hass, tmp_path, freezer, kind, appliance_type="washing_machine", followup_minutes=150
    )
    assert not appliance.starts
    prices.level = "cheap"

    await _press(hass, freezer, appliance, "NODRYER")

    assert len(appliance.starts) == 1


@pytest.mark.parametrize(("runs", "duration"), [(1, "03:00:00"), (2, "01:45:00")])
async def test_one_plug_run_alone_does_not_replace_the_entered_duration(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, runs: int, duration: str
) -> None:
    """It may have been broken off, which a plug cannot tell."""
    home, _ = await _setup_plug(hass, tmp_path, freezer, program_minutes=180)
    appliance_runs.appliances(hass)[f"name:{PLUG}"] = {"type": "washing_machine", "programs": {"": [[0.5, 100]] * runs}}

    await home.set("input_button.plan", "2026-12-14T21:00:00+00:00")

    assert home.searches[0]["duration"] == duration
