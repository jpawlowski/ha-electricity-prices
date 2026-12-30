"""The actions that record appliance runs, answer what to expect and forget."""

from typing import Any

import probatio
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.diagnostics import async_get_config_entry_diagnostics
from custom_components.electricity_prices.utils.appliance_runs import async_setup_appliance_runs
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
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
