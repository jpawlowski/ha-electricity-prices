"""The home battery blueprint, following a recommendation that the test sets."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from datetime import timedelta
from pathlib import Path
import shutil
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.electricity_prices.service_actions import async_setup_services
from custom_components.electricity_prices.utils.automation_memory import (
    async_get_automation_memory,
    async_setup_automation_memory,
)
from homeassistant.core import CoreState, HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import dump

BLUEPRINT = (
    Path(__file__).parents[2]
    / "custom_components/electricity_prices/blueprints/automation/electricity_prices/home_battery.yaml"
)
RECOMMENDATION = "sensor.battery_recommendation"
PAUSE = "input_boolean.cooking"
STATES = ("normal", "hold", "charge", "feed")


async def settle() -> None:
    """Let the automation run up to its next wait; waiting for all tasks would wait for its delays."""
    for _ in range(200):
        await asyncio.sleep(0)
        # Nothing is left to run at this moment; the remaining rounds would only cost time.
        if not asyncio.get_running_loop()._ready:  # noqa: SLF001 - asyncio has no public way to ask
            break


class Device:
    """A battery that takes commands, or does not."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        """Register the actions."""
        self.hass, self.freezer = hass, freezer
        self.commands: list[str] = []
        self.powers: list[int] = []
        self.failures = 0
        self.broken: set[str] = set()
        self.follows = True
        self.notes = async_mock_service(hass, "persistent_notification", "create")
        for name in STATES:
            hass.services.async_register("test", name, self._command)

    async def _command(self, call: ServiceCall) -> None:
        self.commands.append(call.service)
        self.powers.append(call.data.get("power", 0))
        if self.failures or call.service in self.broken:
            self.failures = max(self.failures - 1, 0)
            raise HomeAssistantError("offline")
        if self.follows:
            self.hass.states.async_set("sensor.device", call.service)

    async def advise(self, state: str, **attributes: Any) -> None:
        """Change the recommendation."""
        self.hass.states.async_set(RECOMMENDATION, state, attributes)
        await settle()

    async def pause(self, state: str) -> None:
        """Turn the pause on or off."""
        self.hass.states.async_set(PAUSE, state)
        await settle()

    async def start(self) -> None:
        """Let Home Assistant start."""
        await self.hass.async_start()
        await settle()

    async def shut_down(self) -> None:
        """Run what Home Assistant runs before it stops."""
        for job in list(self.hass._shutdown_jobs):  # noqa: SLF001 - Stopping the test instance would end the test
            self.hass.async_run_hass_job(job.job, *job.args)
        await settle()

    async def wait(self, minutes: float) -> None:
        """Let time pass, one minute at a time, so that timers that set timers run."""
        for _ in range(int(minutes * 2)):
            self.freezer.tick(timedelta(seconds=30))
            async_fire_time_changed(self.hass)
            await settle()


Setup = Callable[..., Any]


@pytest.fixture(autouse=True)
async def stop_automation(hass: HomeAssistant) -> AsyncGenerator[None]:
    """Cancel the pending triggers and wake-ups when a test ends."""
    yield
    if hass.services.has_service("automation", "turn_off"):
        await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
        await async_get_automation_memory(hass).async_remove()


@pytest.fixture
def setup(hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory) -> Setup:
    """Return a function that sets up the automation."""

    async def build(advice: str = "normal", *, running: bool = True, checks: bool = False, **inputs: Any) -> Device:
        freezer.move_to("2026-06-01T10:00:00+02:00")
        device = Device(hass, freezer)
        hass.states.async_set(RECOMMENDATION, advice)
        hass.states.async_set(PAUSE, "off")
        hass.states.async_set("sensor.device", "normal")
        await async_setup_automation_memory(hass)
        async_setup_services(hass)
        hass.config.config_dir = str(tmp_path)
        target = tmp_path / "blueprints" / "automation" / "electricity_prices"
        target.mkdir(parents=True)
        shutil.copy(BLUEPRINT, target)
        if not running:
            hass.set_state(CoreState.not_running)
        values: dict[str, Any] = {
            "recommendation": RECOMMENDATION,
            "pause_entity": PAUSE,
            "allow_charge": True,
            "allow_feed": True,
            "min_switch_time": 0,
            **{f"{name}_actions": [{"action": f"test.{name}", "data": {"power": "{{ power }}"}}] for name in STATES},
        }
        if checks:
            values |= {
                f"{name}_check": [{"condition": "state", "entity_id": "sensor.device", "state": name}]
                for name in STATES
            }
        values |= inputs
        # None leaves the input at its default
        values = {name: value for name, value in values.items() if value is not None}
        config = {"alias": "B", "use_blueprint": {"path": "electricity_prices/home_battery.yaml", "input": values}}
        (tmp_path / "configuration.yaml").write_text(dump({"automation": config}))
        assert await async_setup_component(hass, "automation", {"automation": config})
        await hass.async_block_till_done()
        assert hass.states.get("automation.b").state == "on"
        return device

    return build


async def test_a_command_is_sent_on_a_change_only(setup: Setup) -> None:
    """A new plan with the same state, and the runs in between, send nothing."""
    device = await setup()

    await device.advise("hold")
    await device.advise("hold", updated_at="later")
    await device.wait(5)
    await device.advise("charge")
    await device.advise("normal")
    await device.advise("feed")
    await device.wait(5)

    assert device.commands == ["hold", "charge", "normal", "feed"]
    assert device.powers == [0, 800, 0, 800]


@pytest.mark.parametrize(
    ("inputs", "advice", "sent"),
    [
        pytest.param({"allow_charge": False}, "charge", "hold", id="charging-not-allowed"),
        pytest.param({"allow_feed": False}, "feed", "normal", id="feeding-not-allowed"),
        pytest.param({"charge_actions": None}, "charge", "hold", id="no-charge-actions"),
        pytest.param({"feed_actions": None}, "feed", "normal", id="no-feed-actions"),
    ],
)
async def test_nothing_charges_or_feeds_without_permission_or_actions(
    setup: Setup, inputs: dict[str, Any], advice: str, sent: str
) -> None:
    """Whatever the recommendation says."""
    device = await setup("hold", **inputs)

    await device.advise(advice)
    await device.wait(3)

    assert device.commands[-1] == sent
    assert not {"charge", "feed"} & set(device.commands)


async def test_a_template_with_the_power_works(setup: Setup) -> None:
    """Actions are run where `power` is known."""
    device = await setup(charge_actions=[{"action": "test.charge", "data": {"power": "{{ power / 1000 }}"}}])

    await device.advise("charge")

    assert device.commands[-1] == "charge"
    assert device.powers[-1] == 0.8


async def test_while_paused_the_battery_holds(setup: Setup) -> None:
    """Also a charge ends then, and afterwards the recommendation counts again."""
    device = await setup("charge")
    await device.wait(2)

    await device.pause("on")
    await device.advise("normal")
    await device.advise("charge")
    await device.pause("off")

    assert device.commands == ["hold", "charge", "hold", "charge"]


async def test_a_second_trigger_does_not_lose_a_command_that_is_tried(setup: Setup) -> None:
    """The end of a charge arrives although the pause entity flaps."""
    device = await setup("charge")
    await device.wait(2)
    device.failures = 1

    await device.advise("normal")
    await device.pause("unavailable")
    await device.pause("off")
    await device.wait(5)

    assert device.commands[-2:] == ["normal", "normal"]
    assert device.hass.states.get("sensor.device").state == "normal"


async def test_the_end_of_a_charge_is_tried_until_it_arrives(setup: Setup) -> None:
    """Also beyond three times, with a loud message."""
    device = await setup("charge", notify_devices=["gone"])
    await device.wait(2)
    device.failures = 6

    await device.advise("normal")
    await device.wait(25)

    assert device.commands.count("normal") == 7
    assert device.hass.states.get("sensor.device").state == "normal"
    assert "may still be charging" in _notification(device)


async def test_a_start_of_a_charge_is_tried_three_times(setup: Setup) -> None:
    """Then the user is told and it is left alone."""
    device = await setup("normal", language="de")
    await device.wait(2)
    device.broken = {"charge"}

    await device.advise("charge")
    await device.wait(30)

    assert device.commands.count("charge") == 3
    assert device.commands[-1] == "normal"
    assert "nicht angenommen" in _notification(device)
    assert "vielleicht noch" not in _notification(device)


async def test_a_missing_action_is_tried_again_and_told(setup: Setup) -> None:
    """Also where nothing raises an error the automation could catch."""
    device = await setup("charge", normal_actions=[{"action": "test.gone"}])
    await device.wait(2)

    await device.advise("normal")
    await device.wait(12)

    assert "may still be charging" in _notification(device)


@pytest.mark.parametrize("fallback", ["normal", "hold"])
async def test_without_a_recommendation_the_chosen_state_follows_after_a_while(setup: Setup, fallback: str) -> None:
    """And the user is told once."""
    device = await setup("charge", fallback_state=fallback)
    await device.wait(2)

    await device.advise("unavailable")
    await device.wait(3)
    assert device.commands == ["hold", "charge"]
    await device.wait(8)

    assert device.commands == ["hold", "charge", fallback]
    assert len(device.notes) == 1
    assert "no recommendation" in _notification(device)


async def test_a_removed_recommendation_ends_a_charge(setup: Setup) -> None:
    """The battery or the integration may be gone."""
    device = await setup("charge")
    await device.wait(2)

    device.hass.states.async_remove(RECOMMENDATION)
    await device.wait(10)

    assert device.commands == ["hold", "charge", "normal"]


async def test_a_missing_phone_holds_nothing_back(setup: Setup) -> None:
    """The command goes out, and the message is shown in Home Assistant."""
    device = await setup("charge", notify_devices=["gone"])
    await device.wait(2)

    await device.advise("unavailable")
    await device.wait(10)

    assert device.commands == ["hold", "charge", "normal"]
    assert device.notes


async def test_a_short_gap_changes_nothing(setup: Setup) -> None:
    """The same state after it needs no command."""
    device = await setup("charge")
    await device.wait(2)

    await device.advise("unavailable")
    await device.wait(2)
    await device.advise("charge")

    assert device.commands == ["hold", "charge"]


async def test_nothing_is_sent_after_a_start_before_the_recommendation_is_there(setup: Setup) -> None:
    """The recommendation comes a bit after Home Assistant, and a pause entity may flap meanwhile."""
    device = await setup("unavailable", running=False)

    await device.start()
    await device.pause("unavailable")
    await device.pause("off")
    await device.wait(2)
    assert device.commands == []
    await device.advise("hold")

    assert device.commands == ["hold"]


async def test_a_recommendation_that_never_comes_leads_to_the_chosen_state(setup: Setup) -> None:
    """After the same wait."""
    device = await setup("unavailable", running=False)

    await device.start()
    await device.wait(8)

    assert device.commands == ["normal"]


@pytest.mark.parametrize("advice", ["charge", "feed"])
async def test_before_home_assistant_stops_a_charge_or_feed_in_is_ended(setup: Setup, advice: str) -> None:
    """Nobody would end it before the next start, also without a recommendation at that moment."""
    device = await setup(advice)
    await device.wait(2)
    await device.advise("unavailable")

    await device.shut_down()

    assert device.commands[1:] == [advice, "normal"]


async def test_stopping_sends_nothing_to_a_battery_that_only_holds(setup: Setup) -> None:
    """There is nothing to end."""
    device = await setup("hold")
    await device.wait(2)

    await device.shut_down()

    assert device.commands == ["hold"]


async def test_the_next_switch_waits_but_ending_a_charge_does_not(setup: Setup) -> None:
    """Ten minutes between switches."""
    device = await setup("hold", min_switch_time=10)
    await device.wait(1)

    await device.advise("charge")
    assert device.commands == ["hold"]
    await device.wait(11)
    assert device.commands == ["hold", "charge"]
    await device.advise("hold")

    assert device.commands == ["hold", "charge", "hold"]


async def test_saving_an_automation_neither_skips_the_wait_nor_sends_again(setup: Setup) -> None:
    """What was told is remembered."""
    device = await setup("hold", min_switch_time=10)
    await device.wait(1)
    await device.advise("charge")

    device.hass.bus.async_fire("automation_reloaded")
    await settle()

    assert device.commands == ["hold"]


async def test_only_the_latest_recommendation_counts_after_the_wait(setup: Setup) -> None:
    """A charge that was withdrawn is never sent."""
    device = await setup("hold", min_switch_time=10)
    await device.wait(1)

    await device.advise("charge")
    await device.wait(3)
    await device.advise("hold")
    await device.wait(20)

    assert "charge" not in device.commands


async def test_turned_off_and_on_again_the_battery_is_brought_in_line(setup: Setup) -> None:
    """Within a minute."""
    device = await setup("charge")
    await device.wait(2)
    service = device.hass.services

    await service.async_call("automation", "turn_off", {"entity_id": "automation.b"}, blocking=True)
    await device.advise("normal")
    await service.async_call("automation", "turn_on", {"entity_id": "automation.b"}, blocking=True)
    await device.wait(16)

    assert device.commands == ["hold", "charge", "normal"]


async def test_a_device_that_does_not_follow_is_told_after_three_times(setup: Setup) -> None:
    """The check never comes true."""
    device = await setup("normal", checks=True, language="de")
    await device.wait(2)
    device.follows = False

    await device.advise("hold")
    await device.wait(10)

    assert device.commands == ["normal", "hold", "hold", "hold"]
    assert "nicht angenommen" in _notification(device)


async def test_a_device_that_reports_late_gets_the_command_once(setup: Setup) -> None:
    """The check is looked at again after a while."""
    device = await setup("normal", checks=True)
    await device.wait(2)
    device.follows = False

    await device.advise("hold")
    device.hass.states.async_set("sensor.device", "hold")
    await device.wait(5)

    assert device.commands == ["normal", "hold"]
    assert not device.notes


async def test_a_check_that_cannot_be_worked_out_counts_as_not_taken(setup: Setup) -> None:
    """It ends no run."""
    broken = {"condition": "template", "value_template": "{{ states('sensor.none') | float == 0 }}"}
    device = await setup("charge", normal_check=[broken])
    await device.wait(2)

    await device.advise("normal")
    await device.wait(8)

    assert device.commands.count("normal") >= 3
    assert "may still be charging" in _notification(device)


def _memory(device: Device) -> dict[str, Any]:
    memory = async_get_automation_memory(device.hass)
    return memory.read(memory.key_of("automation.b"))["values"]


@pytest.mark.parametrize(("first", "then"), [("feed", "charge"), ("charge", "feed")])
async def test_the_opposite_state_that_fails_ends_what_runs(setup: Setup, first: str, then: str) -> None:
    """What may be running is kept until the device took something that ends it."""
    device = await setup(first)
    await device.wait(2)
    device.broken = {then}

    await device.advise(then)
    await device.wait(20)

    assert device.hass.states.get("sensor.device").state == "normal"
    assert _memory(device)["running"] == []


async def test_what_runs_is_ended_although_every_later_command_fails_for_a_while(setup: Setup) -> None:
    """Neither the new state nor giving up on it forgets the charge."""
    device = await setup("charge")
    await device.wait(2)
    device.broken = {"normal", "feed", "hold"}

    await device.advise("feed")
    await device.wait(60)
    assert device.hass.states.get("sensor.device").state == "charge"
    device.broken = set()
    await device.wait(20)

    assert device.hass.states.get("sensor.device").state == "normal"


@pytest.mark.parametrize(
    ("first", "then", "left_in"),
    [("charge", "feed", "normal"), ("feed", "charge", "hold"), ("normal", "charge", "hold")],
)
async def test_emptied_actions_leave_nothing_running(setup: Setup, first: str, then: str, left_in: str) -> None:
    """Actions that were added and removed again are an empty list."""
    device = await setup(first, **{f"{then}_actions": []})
    await device.wait(2)

    await device.advise(then)
    await device.wait(2)

    assert device.hass.states.get("sensor.device").state == left_in


async def test_a_memory_that_cannot_be_read_ends_the_charge(setup: Setup) -> None:
    """The integration may be disabled, or its store from a newer version."""
    device = await setup("charge")
    await device.wait(2)
    for action in ("get_automation_memory", "change_automation_memory"):
        device.hass.services.async_remove("electricity_prices", action)

    # As the sensor of an integration that is not loaded looks
    await device.advise("unavailable", restored=True)

    assert device.commands[-1] == "normal"
    assert "not loaded" in _notification(device)


async def test_a_store_that_cannot_be_read_ends_the_charge(setup: Setup) -> None:
    """Also while the recommendation is there."""
    device = await setup("charge")
    await device.wait(2)
    async_get_automation_memory(device.hass)._broken = True  # noqa: SLF001 - A store of a newer version

    await device.advise("hold")

    assert device.commands[-1] == "normal"
    assert "cannot read" in _notification(device)


@pytest.mark.parametrize(("state", "other"), [("hold", "charge"), ("normal", "feed")])
async def test_a_device_that_leaves_the_state_gets_it_again_but_not_for_good(
    setup: Setup, state: str, other: str
) -> None:
    """Looked at where there is a check; a hand on the device is left alone in the end."""
    device = await setup(state, checks=True)
    await device.wait(16)
    sent = len(device.commands)

    for _ in range(6):
        device.hass.states.async_set("sensor.device", other)
        await device.wait(16)

    assert device.commands[sent:] == [state] * 3
    assert "again and again" in _notification(device)
    assert "did not take" not in _notification(device)


async def test_without_a_check_a_state_is_not_sent_again(setup: Setup) -> None:
    """Nothing says that it no longer holds."""
    device = await setup("hold")
    await device.wait(16)
    sent = len(device.commands)

    device.hass.states.async_set("sensor.device", "charge")
    await device.wait(40)

    assert len(device.commands) == sent


async def test_without_a_memory_of_it_a_charge_is_ended_until_the_device_takes_it(setup: Setup) -> None:
    """Nothing known means a charge may be running."""
    device = await setup("charge")
    await device.wait(2)
    await async_get_automation_memory(device.hass).async_remove()
    device.failures = 5

    await device.advise("normal")
    await device.wait(30)

    assert device.hass.states.get("sensor.device").state == "normal"


async def test_pausing_does_not_wait(setup: Setup) -> None:
    """Also right after a switch."""
    device = await setup("hold", min_switch_time=60)
    await device.wait(61)
    await device.advise("normal")
    await device.wait(1)
    assert device.commands[-1] == "normal"

    await device.pause("on")

    assert device.commands[-1] == "hold"


@pytest.mark.parametrize("checks", [False, True])
async def test_a_missing_recommendation_is_told_also_in_the_fallback_state(setup: Setup, checks: bool) -> None:
    """There is nothing to send then."""
    device = await setup("normal", checks=checks)
    await device.wait(2)
    await device.pause("on")
    await device.pause("off")
    await device.wait(2)

    await device.advise("unavailable")
    await device.wait(10)

    assert "no recommendation" in _notification(device)
    assert len(device.notes) == 1


async def test_an_end_that_keeps_failing_is_tried_less_often_and_told_now_and_then(setup: Setup) -> None:
    """A day of it stays bearable."""
    device = await setup("charge")
    await device.wait(2)
    device.broken = {"normal"}

    await device.advise("normal")
    await device.wait(600)

    assert 30 <= device.commands.count("normal") <= 60
    assert 2 <= len(device.notes) <= 4


async def test_a_quiet_battery_wakes_the_automation_rarely(
    setup: Setup, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """So that the logbook and the traces stay readable."""
    device = await setup("hold")
    await device.advise("normal")
    await device.wait(2)
    runs = async_capture_events(hass, "automation_triggered")

    await device.wait(120)

    assert len(runs) <= 9


@pytest.mark.parametrize(("first", "emptied"), [("charge", "normal"), ("charge", "hold"), ("feed", "normal")])
async def test_an_end_without_actions_ends_nothing_and_is_told(setup: Setup, first: str, emptied: str) -> None:
    """Actions that were added and removed again, also with a check that would pass."""
    device = await setup(first, **{f"{emptied}_actions": []})
    await device.wait(2)

    await device.advise(emptied)
    await device.wait(120)

    assert first in _memory(device)["running"]
    assert len(device.notes) == 1
    assert "has no actions" in _notification(device)


@pytest.mark.parametrize("state", ["charge", "feed"])
async def test_a_state_the_device_was_in_is_not_given_up_when_its_check_stops_holding(setup: Setup, state: str) -> None:
    """Charging power tapers off on a full battery."""
    device = await setup(state, checks=True)
    await device.wait(2)
    sent = len(device.commands)
    device.follows = False
    device.hass.states.async_set("sensor.device", "idle")

    await device.wait(120)

    assert device.commands[sent:] == [state] * 3
    assert _memory(device)["told"] == state
    assert "again and again" in _notification(device)


async def test_a_device_that_reports_late_is_not_interrupted(setup: Setup) -> None:
    """The end before a charge runs once, not before every retry."""
    device = await setup("hold", checks=True)
    await device.wait(2)
    sent = len(device.commands)
    device.follows = False

    await device.advise("normal")
    await device.advise("charge")
    await device.wait(1.5)
    device.hass.states.async_set("sensor.device", "charge")
    await device.wait(5)

    assert device.commands[sent:] == ["normal", "hold", "charge", "charge"]


async def test_after_a_restart_the_same_state_is_sent_without_ending_it(setup: Setup) -> None:
    """The memory says that the device took it before."""
    device = await setup("charge", running=False)
    kept = {"told": "charge", "phase": "confirmed", "running": ["charge"], "cleared": "charge", "seen": True}
    await device.hass.services.async_call(
        "electricity_prices", "change_automation_memory", {"automation": "automation.b", "set": kept}, blocking=True
    )

    await device.start()
    await device.wait(2)

    assert device.commands == ["charge"]


async def test_what_is_sent_while_the_sensor_is_gone_is_remembered(setup: Setup) -> None:
    """The actions may well be there, and then the next run knows what the device was told."""
    device = await setup("hold")
    await device.wait(2)
    await device.advise("charge")
    await device.advise("hold")

    await device.advise("unavailable", restored=True)
    assert device.commands[-1] == "normal"
    await device.advise("hold")

    assert device.commands[-1] == "hold"


async def test_changing_between_normal_and_hold_does_not_repeat_the_alert(setup: Setup) -> None:
    """One loud message for an end that does not work."""
    device = await setup("charge")
    await device.wait(2)
    device.broken = {"normal", "hold"}

    for _ in range(3):
        await device.advise("normal")
        await device.wait(20)
        await device.advise("hold")
        await device.wait(20)

    assert _notification(device).count("may still be charging") == 1


async def test_a_device_that_left_hold_and_does_not_obey_is_brought_back_in_the_end(setup: Setup) -> None:
    """It may be charging."""
    device = await setup("hold", checks=True)
    await device.wait(2)
    device.follows = False
    device.hass.states.async_set("sensor.device", "charge")
    await device.wait(60)
    assert "may still be charging" in _notification(device)
    device.follows = True

    await device.wait(20)

    assert device.hass.states.get("sensor.device").state == "hold"


def _phones(hass: HomeAssistant) -> tuple[list[str], list[ServiceCall]]:
    """Two phones, of which only the second still has its action."""
    entry = MockConfigEntry(domain="mobile_app")
    entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    ids = [
        registry.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mobile_app", name)}, name=name).id
        for name in ("Phone A", "Phone B")
    ]
    return ids, async_mock_service(hass, "notify", "mobile_app_phone_b")


async def test_a_phone_whose_action_is_gone_holds_no_other_phone_back(setup: Setup, hass: HomeAssistant) -> None:
    """Nor the command."""
    ids, told = _phones(hass)
    device = await setup("charge", notify_devices=ids)
    await device.wait(2)

    await device.advise("unavailable")
    await device.wait(10)

    assert len(told) == 1
    assert device.commands[-1] == "normal"


async def test_a_phone_whose_action_is_gone_does_not_lose_what_is_noted(setup: Setup, hass: HomeAssistant) -> None:
    """Also where the note comes after the command."""
    ids, _ = _phones(hass)
    device = await setup("hold", notify_devices=ids[:1])
    await device.wait(2)
    await device.advise("unavailable", restored=True)
    # The phones are only tried on the hour while nothing can be remembered
    await device.wait(57)
    await hass.services.async_call(
        "electricity_prices",
        "change_automation_memory",
        {"automation": "automation.b", "set": {"told": "hold"}},
        blocking=True,
    )

    await device.wait(2)

    assert _memory(device)["told"] == "normal"


def _notification(device: Device) -> str:
    return " ".join(str(call.data["message"]) for call in device.notes)
