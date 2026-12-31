"""The actions that record appliance runs, answer what to expect and forget."""

from typing import Any
from unittest.mock import patch

import probatio
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.diagnostics import async_get_config_entry_diagnostics
from custom_components.electricity_prices.utils import appliance_runs
from custom_components.electricity_prices.utils.appliance_runs import (
    async_forget_appliance_runs,
    async_setup_appliance_runs,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr

pytestmark = pytest.mark.integration


async def _call(hass: HomeAssistant, action: str, **data: Any) -> dict[str, Any]:
    response = await hass.services.async_call(DOMAIN, action, data, blocking=True, return_response=True)
    assert response is not None
    return dict(response)


def _washer(hass: HomeAssistant) -> str:
    entry = MockConfigEntry(domain="home_connect")
    entry.add_to_hass(hass)
    return (
        dr.async_get(hass)
        .async_get_or_create(config_entry_id=entry.entry_id, identifiers={("home_connect", "washer")})
        .id
    )


RUN = {"energy_kwh": 0.7, "duration": {"hours": 2, "minutes": 30}}


@pytest.mark.usefixtures("init_integration")
async def test_record_estimate_and_forget(hass: HomeAssistant) -> None:
    """A recorded run is what to expect, until it is forgotten."""
    washer = {"appliance_device_id": _washer(hass)}
    assert await _call(hass, "record_appliance_run", **washer, program="Cotton", **RUN) == {
        "recorded": True,
        "reason": None,
        "runs": 1,
    }
    assert await _call(hass, "get_appliance_estimate", **washer, program="Cotton") == {
        "energy_kwh": 0.7,
        "duration_minutes": 150,
        "source": "program",
        "runs": 1,
    }
    assert await _call(hass, "forget_appliance_runs", **washer) == {"forgotten": 1}
    assert (await _call(hass, "get_appliance_estimate", **washer))["source"] == "none"


@pytest.mark.usefixtures("init_integration")
async def test_a_name_stands_for_an_appliance_behind_a_plug(hass: HomeAssistant) -> None:
    """The name is the same appliance however it is written; an implausible run is turned down."""
    await _call(hass, "record_appliance_run", appliance_name="Dishwasher", appliance_type="dishwasher", **RUN)
    refused = await _call(
        hass, "record_appliance_run", appliance_name="dishwasher", energy_kwh=0, duration={"hours": 1}
    )
    assert refused == {"recorded": False, "reason": "implausible_energy", "runs": 1}
    assert (await _call(hass, "get_appliance_estimate", appliance_name=" DISHWASHER "))["source"] == "appliance"

    assert await _call(hass, "forget_appliance_runs", appliance_name="Dishwasher", program="other") == {"forgotten": 0}
    assert (await _call(hass, "get_appliance_estimate", appliance_name="Dishwasher"))["runs"] == 1


@pytest.mark.parametrize("data", [{}, {"appliance_name": "a", "appliance_device_id": "b"}], ids=["neither", "both"])
@pytest.mark.usefixtures("init_integration")
async def test_exactly_one_way_names_the_appliance(hass: HomeAssistant, data: dict[str, str]) -> None:
    """Neither and both are turned down."""
    with pytest.raises(probatio.Invalid):
        await _call(hass, "get_appliance_estimate", **data)


@pytest.mark.usefixtures("init_integration")
async def test_a_device_that_does_not_exist_is_not_recorded(hass: HomeAssistant) -> None:
    """A wrong device would never be cleaned up."""
    with pytest.raises(ServiceValidationError):
        await _call(hass, "record_appliance_run", appliance_device_id="nothing", **RUN)


async def test_a_removed_appliance_is_forgotten(
    hass: HomeAssistant, init_integration: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """With its device, also one removed while nobody was looking."""
    device_id = _washer(hass)
    await _call(hass, "record_appliance_run", appliance_device_id=device_id, **RUN)
    assert hass_storage[f"{DOMAIN}.appliance_runs"]["data"]["appliances"]

    dr.async_get(hass).async_remove_device(device_id)
    await hass.async_block_till_done()
    assert hass_storage[f"{DOMAIN}.appliance_runs"]["data"]["appliances"] == {}

    hass_storage[f"{DOMAIN}.appliance_runs"]["data"]["appliances"] = {"device:gone": {"type": None, "programs": {}}}
    await async_setup_appliance_runs(hass)
    assert hass_storage[f"{DOMAIN}.appliance_runs"]["data"]["appliances"] == {}


async def test_diagnostics_name_nothing(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Names of appliances and programs are the user's own words."""
    await _call(hass, "record_appliance_run", appliance_name="Anna's washer", program="Anna's shirts", **RUN)
    diagnostics = await async_get_config_entry_diagnostics(hass, init_integration)

    assert diagnostics["appliance_runs"] == [{"known_by": "name", "type": None, "programs": [[[0.7, 150.0]]]}]
    assert "Anna" not in str(diagnostics)


async def test_the_last_entry_takes_the_runs_with_it(
    hass: HomeAssistant, init_integration: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """Nothing stays behind of an integration that is removed."""
    await _call(hass, "record_appliance_run", appliance_name="washer", **RUN)
    await hass.config_entries.async_remove(init_integration.entry_id)
    await hass.async_block_till_done()

    assert f"{DOMAIN}.appliance_runs" not in hass_storage


@pytest.mark.parametrize(
    "stored",
    [
        {"version": 2, "data": {"appliances": {}}},
        {"version": 1, "data": {}},
        {"version": 1, "data": {"appliances": {"name:washer": {"type": None}}}},
    ],
    ids=["newer", "no-appliances", "no-programs"],
)
@pytest.mark.usefixtures("init_integration")
async def test_a_store_that_cannot_be_read_costs_only_its_actions(
    hass: HomeAssistant, hass_storage: dict[str, Any], stored: dict[str, Any]
) -> None:
    """Setup goes on, the actions say why, and the file is left alone."""
    hass_storage[f"{DOMAIN}.appliance_runs"] = {"minor_version": 1, "key": f"{DOMAIN}.appliance_runs", **stored}

    await async_setup_appliance_runs(hass)

    with pytest.raises(HomeAssistantError):
        await _call(hass, "record_appliance_run", appliance_name="washer", **RUN)
    assert hass_storage[f"{DOMAIN}.appliance_runs"]["data"] == stored["data"]


@pytest.mark.usefixtures("init_integration")
async def test_runs_are_still_there_after_a_restart(hass: HomeAssistant) -> None:
    """What was written is what is read."""
    await _call(hass, "record_appliance_run", appliance_name="washer", program="Cotton", **RUN)
    hass.data.pop(appliance_runs._KEY)  # noqa: SLF001

    await async_setup_appliance_runs(hass)

    estimate = await _call(hass, "get_appliance_estimate", appliance_name="washer", program="cotton")
    assert (estimate["source"], estimate["runs"], estimate["duration_minutes"]) == ("program", 1, 150)


async def test_the_file_goes_even_if_nothing_was_loaded(
    hass: HomeAssistant, init_integration: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """A disabled account is never set up and can still be deleted."""
    await _call(hass, "record_appliance_run", appliance_name="washer", **RUN)
    hass.data.pop(appliance_runs._KEY)  # noqa: SLF001

    await async_forget_appliance_runs(hass)

    assert f"{DOMAIN}.appliance_runs" not in hass_storage


async def test_nothing_is_written_after_the_last_account(
    hass: HomeAssistant, init_integration: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """The actions stay registered until the restart."""
    await hass.config_entries.async_remove(init_integration.entry_id)
    await hass.async_block_till_done()

    await _call(hass, "record_appliance_run", appliance_name="washer", **RUN)

    assert f"{DOMAIN}.appliance_runs" not in hass_storage


@pytest.mark.usefixtures("init_integration")
async def test_one_store_writes_for_all_calls(hass: HomeAssistant) -> None:
    """A store of its own for each call would have a write lock of its own."""
    with patch.object(appliance_runs, "_store", wraps=appliance_runs._store) as made:  # noqa: SLF001
        await _call(hass, "record_appliance_run", appliance_name="washer", **RUN)
        await _call(hass, "forget_appliance_runs", appliance_name="washer")

    assert not made.called


@pytest.mark.parametrize(
    "data",
    [
        {"appliance_device_id": ""},
        {"appliance_name": "  "},
        {"appliance_name": "a" * 101},
        {"appliance_name": "a", "program": "p" * 101},
    ],
    ids=["empty-device", "blank-name", "long-name", "long-program"],
)
@pytest.mark.usefixtures("init_integration")
async def test_names_that_name_nothing_are_turned_down(hass: HomeAssistant, data: dict[str, str]) -> None:
    """With a message about the field, not a crash."""
    with pytest.raises(probatio.Invalid):
        await _call(hass, "record_appliance_run", **data, **RUN)


@pytest.mark.usefixtures("init_integration")
async def test_the_appliance_of_a_kind_used_last_answers_for_the_kind(hass: HomeAssistant) -> None:
    """A washer asks how long the dryer takes without knowing which dryer."""
    nothing = await _call(hass, "get_appliance_estimate", appliance_type="dryer")
    assert (nothing["source"], nothing["duration_minutes"], nothing["appliance_name"]) == ("typical", 150, None)

    for name, hours in (("Old", 1), ("New", 2)):
        await _call(
            hass,
            "record_appliance_run",
            appliance_name=name,
            appliance_type="dryer",
            energy_kwh=1.5,
            duration={"hours": hours},
        )
    answer = await _call(hass, "get_appliance_estimate", appliance_type="dryer")
    assert (answer["appliance_name"], answer["duration_minutes"], answer["source"]) == ("new", 120, "appliance")
    assert answer["appliance_device_id"] is None
