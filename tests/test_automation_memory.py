"""What the blueprints remember from one run of an automation to the next, through its actions."""

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_capture_events, async_fire_time_changed

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.utils.automation_memory import (
    async_forget_automation_memory,
    async_get_automation_memory,
    async_setup_automation_memory,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

AUTOMATION = "automation.washer"
EVENT = "electricity_prices_automation_wake"


@pytest.fixture
async def automation(hass: HomeAssistant, init_integration: MockConfigEntry) -> str:
    """An automation with an ID of its own."""
    config = {"id": "washer", "alias": "Washer", "triggers": [], "actions": []}
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()
    return AUTOMATION


async def get(hass: HomeAssistant, automation: str = AUTOMATION) -> dict[str, Any]:
    """Read."""
    result = await hass.services.async_call(
        DOMAIN, "get_automation_memory", {"automation": automation}, blocking=True, return_response=True
    )
    assert result is not None
    return dict(result)


async def change(hass: HomeAssistant, automation: str = AUTOMATION, **data: Any) -> dict[str, Any]:
    """Change."""
    result = await hass.services.async_call(
        DOMAIN, "change_automation_memory", {"automation": automation, **data}, blocking=True, return_response=True
    )
    assert result is not None
    return dict(result)


@pytest.mark.integration
async def test_values_are_set_added_and_removed(hass: HomeAssistant, automation: str) -> None:
    """One change at a time, and only what is named."""
    assert await get(hass) == {"values": {}, "revision": 0, "empty_inputs": []}

    await change(hass, set={"owner": 1, "phones": ["a", "b"], "waiting": True})
    await change(hass, add={"energy": 0.5})
    result = await change(hass, add={"energy": 0.25}, set={"owner": None})

    assert result == {
        "changed": True,
        "values": {"phones": ["a", "b"], "waiting": True, "energy": 0.75},
        "revision": 3,
    }
    assert await get(hass) == {"values": result["values"], "revision": 3, "empty_inputs": []}


@pytest.mark.integration
async def test_a_change_can_depend_on_what_is_there(hass: HomeAssistant, automation: str) -> None:
    """So that of two runs only one takes something up."""
    first = await change(hass, expect={"owner": None}, set={"owner": 1})
    second = await change(hass, expect={"owner": None}, set={"owner": 2})

    assert first["changed"] is True
    assert second == {"changed": False, "values": {"owner": 1}, "revision": 1}


@pytest.mark.integration
async def test_a_renamed_automation_keeps_its_values_and_a_removed_one_loses_them(
    hass: HomeAssistant, automation: str
) -> None:
    """It is known by its ID in the registry."""
    await change(hass, set={"owner": 1})
    registry = er.async_get(hass)

    registry.async_update_entity(AUTOMATION, new_entity_id="automation.dryer")
    await hass.async_block_till_done()
    assert (await get(hass, "automation.dryer"))["values"] == {"owner": 1}

    memory = async_get_automation_memory(hass)
    key = memory.key_of("automation.dryer")
    registry.async_remove("automation.dryer")
    await hass.async_block_till_done()
    assert memory.read(key) == {"values": {}, "revision": 0}


@pytest.mark.integration
async def test_the_values_survive_a_restart(
    hass: HomeAssistant, automation: str, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """Written a few seconds after a change."""
    await change(hass, set={"owner": 1})
    freezer.tick(timedelta(seconds=10))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass_storage[f"{DOMAIN}.automation_memory"]["data"]["automations"]

    await async_setup_automation_memory(hass)

    assert (await get(hass))["values"] == {"owner": 1}


@pytest.mark.integration
async def test_a_time_that_has_come_wakes_the_automation_until_it_is_taken_away(
    hass: HomeAssistant, automation: str, freezer: FrozenDateTimeFactory
) -> None:
    """And again every five minutes."""
    events = async_capture_events(hass, EVENT)
    await change(hass, set={"wake_release": dt_util.utcnow().timestamp() + 60})

    async def pass_time(minutes: float) -> None:
        for _ in range(int(minutes * 2)):
            freezer.tick(timedelta(seconds=30))
            async_fire_time_changed(hass)
            await hass.async_block_till_done()

    await pass_time(0.5)
    assert not events
    await pass_time(1)
    assert [event.data for event in events] == [{"automation": AUTOMATION, "name": "release"}]
    await pass_time(6)
    assert len(events) == 2

    await change(hass, set={"wake_release": None})
    await pass_time(11)
    assert len(events) == 2


@pytest.mark.integration
async def test_changes_in_quick_succession_do_not_put_the_write_off(
    hass: HomeAssistant, automation: str, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """An automation that writes every few seconds would otherwise hold back what all of them keep."""
    for count in range(5):
        await change(hass, set={"count": count})
        freezer.tick(timedelta(seconds=3))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    assert hass_storage[f"{DOMAIN}.automation_memory"]["data"]["automations"]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("data", "key"),
    [
        pytest.param({"set": {f"f{index}": 1 for index in range(33)}}, "automation_memory_too_large", id="fields"),
        pytest.param({"set": {"text": "x" * 5000}}, "automation_memory_too_large", id="bytes"),
        pytest.param({"set": {"name": "x"}, "add": {"name": 1}}, "automation_memory_not_a_number", id="add-to-text"),
        pytest.param({"set": {"wake_x": 1_767_000_000_000}}, "automation_memory_not_a_time", id="milliseconds"),
        pytest.param({"set": {"wake_x": float("inf")}}, "automation_memory_not_a_time", id="never"),
        pytest.param({"set": {"wake_x": "soon"}}, "automation_memory_not_a_time", id="text-as-time"),
        pytest.param({"add": {"wake_x": "inf"}}, "automation_memory_not_a_time", id="added-time"),
        pytest.param({"set": {"energy": float("nan")}}, "automation_memory_out_of_range", id="not-a-number"),
        pytest.param({"set": {"count": 2**70}}, "automation_memory_out_of_range", id="huge"),
    ],
)
async def test_what_does_not_fit_is_refused(
    hass: HomeAssistant, automation: str, data: dict[str, Any], key: str
) -> None:
    """Nothing is changed then."""
    with pytest.raises(ServiceValidationError) as raised:
        await change(hass, **data)

    assert raised.value.translation_key == key
    assert (await get(hass))["values"] == {}
    # Nothing was left behind that would fail the next change
    assert (await change(hass, set={"wake_x": dt_util.utcnow().timestamp() + 60}))["changed"] is True
    await change(hass, set={"wake_x": None})


@pytest.mark.integration
async def test_the_file_goes_also_where_the_memory_was_never_loaded(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    """A disabled account is deleted after a restart, without the integration having been set up."""
    key = f"{DOMAIN}.automation_memory"
    hass_storage[key] = {"version": 1, "key": key, "data": {"automations": {}}}

    await async_forget_automation_memory(hass)

    assert key not in hass_storage


@pytest.mark.integration
async def test_only_an_automation_has_a_memory(hass: HomeAssistant, automation: str) -> None:
    """Anything else is named."""
    with pytest.raises(ServiceValidationError) as raised:
        await get(hass, "automation.nothing")

    assert raised.value.translation_key == "automation_memory_unknown"
