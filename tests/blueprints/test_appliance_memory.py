"""The appliance blueprints and the memory of the integration: wake-ups, failures and what is lost."""

from datetime import timedelta
from pathlib import Path
import shutil

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.electricity_prices.service_actions import automation_memory as actions
from custom_components.electricity_prices.utils.automation_memory import async_get_automation_memory
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from tests.blueprints.memory import async_setup_memory, break_memory, remembered
from tests.blueprints.test_appliance_blueprints import (
    BLUEPRINTS,
    PLUG,
    _setup_plug,
    stop_automation,  # noqa: F401 - An autouse fixture for this module too
    tick_through,
)
from tests.blueprints.test_appliance_home_connect_local import REMOTE, _setup as _setup_local
from tests.blueprints.test_waiting_for_a_day import DEADLINE_HELPER, _with_deadline_helper
from tests.blueprints.test_waiting_for_prices import HOME_CONNECT, _appliance, _latest, _restart, _to


def _break_writing(hass: HomeAssistant) -> None:
    async def unwritable(_call: ServiceCall) -> None:
        raise HomeAssistantError("unwritable")

    hass.services.async_register(
        "electricity_prices",
        actions.CHANGE_AUTOMATION_MEMORY_SERVICE_NAME,
        unwritable,
        supports_response=SupportsResponse.OPTIONAL,
    )


async def _passes(hass: HomeAssistant, freezer: FrozenDateTimeFactory, minutes: int) -> None:
    await tick_through(hass, freezer, minutes * 60, step=30, fire_all=False)


async def test_a_wake_of_one_automation_leaves_the_other_alone(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Both hear every wake-up call; each acts on its own only."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2026-12-14T22:00:00+01:00")
    hass.config.config_dir = str(tmp_path)
    target = tmp_path / "blueprints" / "automation" / "electricity_prices"
    target.mkdir(parents=True)
    shutil.copy(BLUEPRINTS / "appliance_smart_plug.yaml", target)
    switched: list[ServiceCall] = []

    async def turn_on(call: ServiceCall) -> None:
        switched.append(call)

    hass.services.async_register("switch", "turn_on", turn_on)
    await async_setup_memory(hass)
    automations = [
        {
            "alias": name,
            "use_blueprint": {
                "path": "electricity_prices/appliance_smart_plug.yaml",
                "input": {
                    "appliance_type": "washing_machine",
                    "appliance_switch": f"switch.{name}",
                    "plan_button": f"input_button.{name}",
                    "notify_devices": [],
                },
            },
        }
        for name in ("first", "second")
    ]
    assert await async_setup_component(hass, "automation", {"automation": automations})
    await hass.async_block_till_done()
    memory = async_get_automation_memory(hass)
    now = int(dt_util.utcnow().timestamp())
    for name, wait in (("first", 60), ("second", 7200)):
        memory.change(
            memory.key_of(f"automation.{name}"),
            expect={},
            values={"start": now + wait, "end": now + wait + 7200, "wake_start": now + wait},
            add={},
        )

    await _passes(hass, freezer, 2)

    assert [call.data["entity_id"] for call in switched] == [["switch.first"]]
    second = memory.read(memory.key_of("automation.second"))["values"]
    assert second["start"] == now + 7200


async def test_the_plug_is_not_switched_on_again_when_the_start_cannot_be_kept(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """The command goes out, the write fails and the wake-up repeats."""
    async_mock_service(hass, "persistent_notification", "create")
    home, switched = await _setup_plug(hass, tmp_path, freezer)
    await home.set("input_button.plan", "2026-12-14T21:00:00+00:00")
    start = dt_util.utc_from_timestamp(remembered(hass)[0])
    _break_writing(hass)

    await _to(hass, freezer, start + timedelta(minutes=30))

    assert len(switched) == 1
    assert hass.states.is_state(PLUG, "on")
    assert remembered(hass)[0] == start.timestamp()


@pytest.mark.parametrize("kind", HOME_CONNECT)
async def test_a_program_is_sent_once_when_that_cannot_be_kept(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, kind: str
) -> None:
    """The held program goes out at its latest start, though the memory keeps waking for it."""
    async_mock_service(hass, "persistent_notification", "create")
    appliance, prices = await _appliance(hass, tmp_path, freezer, kind)
    prices.fail = True
    _break_writing(hass)

    await _to(hass, freezer, _latest(prices) + timedelta(minutes=30))
    await tick_through(hass, freezer, 90)

    assert len(appliance.starts) == 1


async def test_nothing_is_switched_while_the_memory_cannot_be_read(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """The smart plug says so and leaves the plug alone."""
    notifications = async_mock_service(hass, "persistent_notification", "create")
    home, switched = await _setup_plug(hass, tmp_path, freezer)
    break_memory(hass)

    await home.set("input_button.plan", "2026-12-14T21:00:00+00:00")

    assert not switched
    assert not home.searches
    assert notifications[0].data["notification_id"] == f"electricity_prices_memory_{PLUG}"


async def test_a_restart_that_finds_nothing_remembered_says_so_and_starts_nothing(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Remote Start is on, but whether a plan was lost or cancelled cannot be told apart."""
    notifications = async_mock_service(hass, "persistent_notification", "create")
    appliance = await _setup_local(hass, tmp_path, freezer)
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
    await appliance.set(REMOTE, "on")
    await hass.services.async_call("automation", "turn_on", {"entity_id": "all"}, blocking=True)

    await _restart(hass)
    await tick_through(hass, freezer, 30, fire_all=False)

    assert not appliance.starts
    assert notifications[-1].data["notification_id"].startswith("electricity_prices_forgotten_")


@pytest.mark.parametrize("state", ["unavailable", "unknown"])
async def test_a_deadline_helper_without_a_time_says_nothing(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, caplog: pytest.LogCaptureFixture, state: str
) -> None:
    """Neither going away nor coming back is a moved deadline."""
    appliance, _ = await _with_deadline_helper(hass, tmp_path, freezer, "home_connect")
    told = len(appliance.messages)

    await appliance.set(DEADLINE_HELPER, state)
    await appliance.set(DEADLINE_HELPER, "07:00:00")

    assert not [each for each in appliance.messages[told:] if each.data["data"].get("tag", "").endswith("_deadline")]
    assert "today_at" not in caplog.text
